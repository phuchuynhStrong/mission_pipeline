import 'dart:async';
import 'dart:convert';
import 'dart:io' show Platform;

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

/// Parsed deep-link target from a Fleet Hub FCM notification payload.
class PushNotificationTarget {
  const PushNotificationTarget({
    required this.kind,
    this.itemId,
    this.machineId,
    this.slug,
    this.missionId,
  });

  final String kind;
  final String? itemId;
  final String? machineId;
  final String? slug;
  final String? missionId;

  static PushNotificationTarget? fromData(Map<String, dynamic> data) {
    final kind = (data['kind'] ?? '').toString().trim();
    if (kind.isEmpty) return null;
    String? nonEmpty(dynamic raw) {
      final s = (raw ?? '').toString().trim();
      return s.isEmpty ? null : s;
    }

    return PushNotificationTarget(
      kind: kind,
      itemId: nonEmpty(data['item_id']),
      machineId: nonEmpty(data['machine_id']),
      slug: nonEmpty(data['slug']),
      missionId: nonEmpty(data['mission_id']),
    );
  }

  Map<String, dynamic> toJson() => {
    'kind': kind,
    if (itemId != null) 'item_id': itemId,
    if (machineId != null) 'machine_id': machineId,
    if (slug != null) 'slug': slug,
    if (missionId != null) 'mission_id': missionId,
  };
}

/// Top-level FCM background handler (runs in background isolate when needed).
@pragma('vm:entry-point')
Future<void> firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  try {
    if (Firebase.apps.isEmpty) {
      await Firebase.initializeApp();
    }
  } catch (_) {
    // Ignore when Firebase is not configured for this platform.
  }
}

/// Abstraction over Firebase Cloud Messaging + local foreground alerts.
abstract class PushService {
  Future<void> initialize();
  Future<String?> getToken();
  Stream<String> get onTokenRefresh;
  Stream<PushNotificationTarget> get onNotificationTap;
  void dispose();
}

/// No-op push service for tests and unsupported platforms.
class NoopPushService implements PushService {
  @override
  Future<void> initialize() async {}

  @override
  Future<String?> getToken() async => null;

  @override
  Stream<String> get onTokenRefresh => const Stream<String>.empty();

  @override
  Stream<PushNotificationTarget> get onNotificationTap =>
      const Stream<PushNotificationTarget>.empty();

  @override
  void dispose() {}
}

/// Real FCM + local notification service for Android / iOS.
class FirebasePushService implements PushService {
  static const String _androidChannelId = 'fleet_alerts';
  static const String _androidChannelName = 'Fleet Alerts';
  static const String _androidChannelDesc =
      'Escalations, mission status updates, and machine health alerts';

  final FlutterLocalNotificationsPlugin _localNotifications =
      FlutterLocalNotificationsPlugin();
  final StreamController<String> _tokenRefreshController =
      StreamController<String>.broadcast();
  final StreamController<PushNotificationTarget> _tapController =
      StreamController<PushNotificationTarget>.broadcast();

  StreamSubscription<String>? _tokenSub;
  StreamSubscription<RemoteMessage>? _foregroundSub;
  StreamSubscription<RemoteMessage>? _openedAppSub;

  bool _initialized = false;
  bool _available = false;
  int _nextLocalNotificationId = 1000;

  bool get _isSupportedPlatform {
    if (kIsWeb) return false;
    if (Platform.environment.containsKey('FLUTTER_TEST')) return false;
    return Platform.isAndroid || Platform.isIOS;
  }

  @override
  Stream<String> get onTokenRefresh => _tokenRefreshController.stream;

  @override
  Stream<PushNotificationTarget> get onNotificationTap => _tapController.stream;

  @override
  Future<void> initialize() async {
    if (_initialized) return;
    _initialized = true;
    if (!_isSupportedPlatform) return;

    try {
      if (Firebase.apps.isEmpty) {
        await Firebase.initializeApp();
      }
      _available = true;
    } catch (e) {
      debugPrint('PushService: Firebase init skipped ($e)');
      return;
    }

    FirebaseMessaging.onBackgroundMessage(firebaseMessagingBackgroundHandler);

    final messaging = FirebaseMessaging.instance;

    try {
      await messaging.requestPermission(
        alert: true,
        badge: true,
        sound: true,
      );
      await messaging.setForegroundNotificationPresentationOptions(
        alert: true,
        badge: true,
        sound: true,
      );
    } catch (e) {
      debugPrint('PushService: permission request failed ($e)');
    }

    await _initLocalNotifications();

    // Hub FCM HTTP v1 sender uses `message.token` (classic registration token).
    // ignore: deprecated_member_use
    _tokenSub = messaging.onTokenRefresh.listen((token) {
      final trimmed = token.trim();
      if (trimmed.isNotEmpty && !_tokenRefreshController.isClosed) {
        _tokenRefreshController.add(trimmed);
      }
    });

    _foregroundSub = FirebaseMessaging.onMessage.listen(_handleForegroundMessage);
    _openedAppSub = FirebaseMessaging.onMessageOpenedApp.listen(_emitTapFromRemote);

    try {
      final initialMessage = await messaging.getInitialMessage();
      if (initialMessage != null) {
        _emitTapFromRemote(initialMessage);
      }
    } catch (e) {
      debugPrint('PushService: getInitialMessage failed ($e)');
    }
  }

  Future<void> _initLocalNotifications() async {
    try {
      const androidInit = AndroidInitializationSettings('@mipmap/ic_launcher');
      const darwinInit = DarwinInitializationSettings();
      const settings = InitializationSettings(
        android: androidInit,
        iOS: darwinInit,
      );

      await _localNotifications.initialize(
        settings: settings,
        onDidReceiveNotificationResponse: (response) {
          final raw = response.payload;
          if (raw == null || raw.isEmpty) return;
          try {
            final decoded = jsonDecode(raw);
            if (decoded is Map<String, dynamic>) {
              final target = PushNotificationTarget.fromData(decoded);
              if (target != null && !_tapController.isClosed) {
                _tapController.add(target);
              }
            }
          } catch (_) {
            // Ignore malformed local payload.
          }
        },
      );

      if (Platform.isAndroid) {
        const channel = AndroidNotificationChannel(
          _androidChannelId,
          _androidChannelName,
          description: _androidChannelDesc,
          importance: Importance.high,
        );
        await _localNotifications
            .resolvePlatformSpecificImplementation<
                AndroidFlutterLocalNotificationsPlugin>()
            ?.createNotificationChannel(channel);
      }
    } catch (e) {
      debugPrint('PushService: local notifications init failed ($e)');
    }
  }

  Future<void> _handleForegroundMessage(RemoteMessage message) async {
    final notification = message.notification;
    final title = notification?.title ??
        (message.data['title']?.toString().trim().isNotEmpty == true
            ? message.data['title'].toString().trim()
            : 'Pactory');
    final body = notification?.body ??
        (message.data['body']?.toString().trim() ?? '');

    if (title.isEmpty && body.isEmpty) return;

    // On iOS, setForegroundNotificationPresentationOptions already renders the banner.
    if (!Platform.isAndroid) return;

    final payload = message.data.isNotEmpty ? jsonEncode(message.data) : null;
    try {
      await _localNotifications.show(
        id: _nextLocalNotificationId++,
        title: title,
        body: body,
        notificationDetails: const NotificationDetails(
          android: AndroidNotificationDetails(
            _androidChannelId,
            _androidChannelName,
            channelDescription: _androidChannelDesc,
            importance: Importance.high,
            priority: Priority.high,
            icon: '@mipmap/ic_launcher',
          ),
        ),
        payload: payload,
      );
    } catch (e) {
      debugPrint('PushService: failed to show foreground notification ($e)');
    }
  }

  void _emitTapFromRemote(RemoteMessage message) {
    final target = PushNotificationTarget.fromData(message.data);
    if (target != null && !_tapController.isClosed) {
      _tapController.add(target);
    }
  }

  @override
  Future<String?> getToken() async {
    if (!_initialized) {
      await initialize();
    }
    if (!_available) return null;
    try {
      // ignore: deprecated_member_use
      final token = await FirebaseMessaging.instance.getToken();
      final trimmed = token?.trim();
      return (trimmed != null && trimmed.isNotEmpty) ? trimmed : null;
    } catch (e) {
      debugPrint('PushService: getToken failed ($e)');
      return null;
    }
  }

  @override
  void dispose() {
    _tokenSub?.cancel();
    _foregroundSub?.cancel();
    _openedAppSub?.cancel();
    _tokenRefreshController.close();
    _tapController.close();
  }
}
