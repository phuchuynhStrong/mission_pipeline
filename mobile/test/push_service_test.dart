import 'dart:async';
import 'dart:convert';

import 'package:fleet_mobile/api/hub_client.dart';
import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:fleet_mobile/services/push_service.dart';
import 'package:fleet_mobile/state/fleet_store.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class FakePushService implements PushService {
  FakePushService({this.initialToken});

  String? initialToken;
  bool initialized = false;
  final StreamController<String> tokenController =
      StreamController<String>.broadcast();
  final StreamController<PushNotificationTarget> tapController =
      StreamController<PushNotificationTarget>.broadcast();

  @override
  Future<void> initialize() async {
    initialized = true;
  }

  @override
  Future<String?> getToken() async => initialToken;

  @override
  Stream<String> get onTokenRefresh => tokenController.stream;

  @override
  Stream<PushNotificationTarget> get onNotificationTap => tapController.stream;

  @override
  void dispose() {
    tokenController.close();
    tapController.close();
  }
}

void main() {
  test('PushNotificationTarget.fromData parses Hub payload fields', () {
    final target = PushNotificationTarget.fromData({
      'kind': 'escalation',
      'item_id': 'esc-42',
      'machine_id': 'mac-1',
      'slug': 'app',
      'mission_id': 'm10',
    });
    expect(target, isNotNull);
    expect(target!.kind, 'escalation');
    expect(target.itemId, 'esc-42');
    expect(target.machineId, 'mac-1');
    expect(target.slug, 'app');
    expect(target.missionId, 'm10');

    expect(PushNotificationTarget.fromData({}), isNull);
  });

  test('FleetStore syncs FCM token on init and onTokenRefresh in paired mode', () async {
    final postedTokens = <String>[];
    final mockHttp = MockClient((request) async {
      if (request.url.path == '/api/mobile/devices/me' &&
          request.method == 'POST') {
        final decoded = jsonDecode(request.body) as Map<String, dynamic>;
        postedTokens.add(decoded['push_token'] as String);
        return http.Response(jsonEncode({'ok': true}), 200);
      }
      if (request.url.path == '/api/state') {
        return http.Response(
          jsonEncode({'items': [], 'missions': [], 'machines': []}),
          200,
        );
      }
      if (request.url.path == '/api/repos') {
        return http.Response(jsonEncode({'repos': []}), 200);
      }
      if (request.url.path == '/api/mobile/release') {
        return http.Response('', 404);
      }
      return http.Response('{}', 200);
    });

    final push = FakePushService(initialToken: 'fcm-token-1');
    final storage = InMemoryConnectionStorage(
      const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'dev-secret',
        deviceId: 'dev-1',
        authMode: AuthMode.paired,
      ),
    );
    final store = FleetStore(
      storage: storage,
      clientFactory: (baseUrl, token) =>
          HubClient(baseUrl: baseUrl, token: token, httpClient: mockHttp),
      pushService: push,
      enableSse: false,
    );

    await store.init();
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(push.initialized, isTrue);
    expect(postedTokens, ['fcm-token-1']);

    push.tokenController.add('fcm-token-2');
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(postedTokens, ['fcm-token-1', 'fcm-token-2']);

    push.tapController.add(
      const PushNotificationTarget(kind: 'mission_done', missionId: 'm10'),
    );
    await Future<void>.delayed(const Duration(milliseconds: 20));
    final tapped = store.consumePendingNotificationTap();
    expect(tapped?.kind, 'mission_done');
    expect(tapped?.missionId, 'm10');
    expect(store.consumePendingNotificationTap(), isNull);

    store.dispose();
    push.dispose();
  });

  test('FleetStore skips push token sync in direct auth mode', () async {
    var deviceUpdates = 0;
    final mockHttp = MockClient((request) async {
      if (request.url.path == '/api/mobile/devices/me') {
        deviceUpdates++;
        return http.Response(jsonEncode({'error': 'device_token_required'}), 403);
      }
      if (request.url.path == '/api/state') {
        return http.Response(
          jsonEncode({'items': [], 'missions': [], 'machines': []}),
          200,
        );
      }
      return http.Response('{}', 200);
    });

    final push = FakePushService(initialToken: 'fcm-token-direct');
    final storage = InMemoryConnectionStorage(
      const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'dash-token',
        authMode: AuthMode.direct,
      ),
    );
    final store = FleetStore(
      storage: storage,
      clientFactory: (baseUrl, token) =>
          HubClient(baseUrl: baseUrl, token: token, httpClient: mockHttp),
      pushService: push,
      enableSse: false,
    );

    await store.init();
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(deviceUpdates, 0);

    store.dispose();
    push.dispose();
  });
}
