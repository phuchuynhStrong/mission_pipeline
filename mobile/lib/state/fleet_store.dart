import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../api/hub_client.dart';
import '../models/fleet_models.dart';
import '../services/ota_updater.dart';
import '../services/push_service.dart';

abstract class ConnectionStorage {
  Future<ConnectionConfig?> load();
  Future<void> save(ConnectionConfig config);
  Future<void> clear();
}

class SharedPreferencesConnectionStorage implements ConnectionStorage {
  static const String _key = 'fleet_hub_connection_v1';

  @override
  Future<ConnectionConfig?> load() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_key);
    if (raw == null || raw.isEmpty) return null;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map<String, dynamic>) {
        final cfg = ConnectionConfig.fromJson(decoded);
        if (cfg.hubUrl.isNotEmpty && cfg.token.isNotEmpty) return cfg;
      }
    } catch (_) {
      // Corrupted entry; treat as unpaired.
    }
    return null;
  }

  @override
  Future<void> save(ConnectionConfig config) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_key, jsonEncode(config.toJson()));
  }

  @override
  Future<void> clear() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_key);
  }
}

class InMemoryConnectionStorage implements ConnectionStorage {
  InMemoryConnectionStorage([this._config]);

  ConnectionConfig? _config;

  @override
  Future<ConnectionConfig?> load() async => _config;

  @override
  Future<void> save(ConnectionConfig config) async {
    _config = config;
  }

  @override
  Future<void> clear() async {
    _config = null;
  }
}

typedef HubClientFactory = HubClient Function(String baseUrl, String token);
typedef PairExchangeFn = Future<PairExchangeResult> Function({
  required String hubUrl,
  required String code,
  required String name,
  required String platform,
});

/// Central ChangeNotifier store for Fleet Hub connection, live state, and actions.
class FleetStore extends ChangeNotifier {
  FleetStore({
    ConnectionStorage? storage,
    HubClientFactory? clientFactory,
    PairExchangeFn? pairExchangeFn,
    OtaUpdater? otaUpdater,
    PushService? pushService,
    this.enableSse = true,
  }) : _storage = storage ?? SharedPreferencesConnectionStorage(),
       _clientFactory = clientFactory ?? _defaultClientFactory,
       _pairExchangeFn = pairExchangeFn ?? _defaultPairExchange,
       _otaUpdater = otaUpdater ?? MethodChannelOtaUpdater(),
       _pushService = pushService ?? FirebasePushService(),
       _ownsPushService = pushService == null;

  static HubClient _defaultClientFactory(String baseUrl, String token) =>
      HubClient(baseUrl: baseUrl, token: token);

  static Future<PairExchangeResult> _defaultPairExchange({
    required String hubUrl,
    required String code,
    required String name,
    required String platform,
  }) => HubClient.pairExchange(
    hubUrl: hubUrl,
    code: code,
    name: name,
    platform: platform,
  );

  final ConnectionStorage _storage;
  final HubClientFactory _clientFactory;
  final PairExchangeFn _pairExchangeFn;
  final OtaUpdater _otaUpdater;
  final PushService _pushService;
  final bool _ownsPushService;
  final bool enableSse;

  HubClient? _client;
  StreamSubscription<String>? _sseSub;
  StreamSubscription<String>? _pushTokenSub;
  StreamSubscription<PushNotificationTarget>? _pushTapSub;
  String? _lastSyncedPushToken;
  PushNotificationTarget? _pendingNotificationTap;
  DateTime? _lastUpdateCheckAt;
  int? _dismissedUpdateBuild;

  ConnectionConfig? _config;
  BootstrapInfo? _bootstrap;
  FleetState _state = const FleetState();
  List<RepoInfo> _repos = const [];
  HealthData? _health;
  List<ProposalItem> _proposals = const [];
  bool _healthLoading = false;
  String? _healthError;
  String? _machineFilter;
  bool _initialized = false;
  bool _loading = false;
  bool _actionBusy = false;
  bool _sseConnected = false;
  String? _error;
  ThemeMode _themeMode = ThemeMode.system;
  InstalledAppVersion? _installedVersion;
  AppReleaseInfo? _availableUpdate;
  bool _updateBusy = false;
  int? _updateProgress;
  String? _updateMessage;
  final Map<String, List<DraftAnnotation>> _draftAnnotations = {};
  final Map<String, Uint8List> _optionImageCache = {};
  int _draftAnnotationSeq = 0;

  ConnectionConfig? get config => _config;
  BootstrapInfo? get bootstrap => _bootstrap;
  FleetState get state => _state;
  List<RepoInfo> get repos => _repos;
  HealthData? get health => _health;
  List<ProposalItem> get proposals => _proposals;
  bool get healthLoading => _healthLoading;
  String? get healthError => _healthError;
  String? get machineFilter => _machineFilter;
  bool get initialized => _initialized;
  bool get loading => _loading;
  bool get actionBusy => _actionBusy;
  bool get sseConnected => _sseConnected;
  String? get error => _error;
  bool get isConnected => _config != null && _client != null;
  ThemeMode get themeMode => _themeMode;
  InstalledAppVersion? get installedVersion => _installedVersion;
  ServerBuildInfo? get serverBuild =>
      _state.serverBuild ?? _bootstrap?.serverBuild;
  AppReleaseInfo? get availableUpdate => _availableUpdate;
  bool get updateBusy => _updateBusy;
  int? get updateProgress => _updateProgress;
  String? get updateMessage => _updateMessage;
  PushNotificationTarget? get pendingNotificationTap =>
      _pendingNotificationTap;

  List<DraftAnnotation> draftAnnotationsFor(String itemId) {
    return List.unmodifiable(_draftAnnotations[itemId] ?? const []);
  }

  DraftAnnotation addDraftAnnotation(String itemId, DraftAnnotation annotation) {
    final list = _draftAnnotations.putIfAbsent(itemId, () => []);
    _draftAnnotationSeq++;
    final id = annotation.id.isNotEmpty
        ? annotation.id
        : 'ann_$_draftAnnotationSeq';
    int? pin = annotation.pin;
    if (annotation.isImagePin && (pin == null || pin <= 0)) {
      pin = list.where((a) => a.isImagePin).length + 1;
    }
    final stored = DraftAnnotation(
      id: id,
      kind: annotation.kind,
      file: annotation.file,
      lineStart: annotation.lineStart,
      lineEnd: annotation.lineEnd,
      quote: annotation.quote,
      xPct: annotation.xPct,
      yPct: annotation.yPct,
      pin: pin,
      comment: annotation.comment.trim(),
      version: annotation.version,
    );
    list.add(stored);
    notifyListeners();
    return stored;
  }

  void removeDraftAnnotation(String itemId, String annotationId) {
    final list = _draftAnnotations[itemId];
    if (list == null) return;
    final before = list.length;
    list.removeWhere((a) => a.id == annotationId);
    if (list.length == before) return;
    if (list.isEmpty) {
      _draftAnnotations.remove(itemId);
    } else {
      // Renumber remaining image pins sequentially.
      var pinNum = 0;
      for (var i = 0; i < list.length; i++) {
        final a = list[i];
        if (a.isImagePin) {
          pinNum++;
          if (a.pin != pinNum) {
            list[i] = DraftAnnotation(
              id: a.id,
              kind: a.kind,
              file: a.file,
              xPct: a.xPct,
              yPct: a.yPct,
              pin: pinNum,
              comment: a.comment,
              version: a.version,
            );
          }
        }
      }
    }
    notifyListeners();
  }

  void clearDraftAnnotations(String itemId) {
    if (_draftAnnotations.remove(itemId) != null) {
      notifyListeners();
    }
  }

  PushNotificationTarget? consumePendingNotificationTap() {
    final target = _pendingNotificationTap;
    _pendingNotificationTap = null;
    return target;
  }

  void setThemeMode(ThemeMode mode) {
    if (_themeMode == mode) return;
    _themeMode = mode;
    notifyListeners();
  }

  void clearError() {
    if (_error == null) return;
    _error = null;
    notifyListeners();
  }

  Future<void> init() async {
    if (_initialized) return;
    _loading = true;
    notifyListeners();
    try {
      await _initPush();
      _installedVersion = await _otaUpdater.getInstalledVersion();
      final saved = await _storage.load();
      if (saved != null) {
        _attachConfig(saved);
        await refresh(bypassEtag: true, silent: true);
        unawaited(refreshRepos());
        unawaited(checkForUpdate());
        unawaited(syncPushToken());
        _startSse();
      }
    } catch (e) {
      _error = _formatError(e);
    } finally {
      _initialized = true;
      _loading = false;
      notifyListeners();
    }
  }

  /// Hydrate state directly in tests or previews without a network round-trip.
  @visibleForTesting
  void seedForTest({
    ConnectionConfig? config,
    FleetState? state,
    List<RepoInfo>? repos,
    HealthData? health,
    List<ProposalItem>? proposals,
    String? machineFilter,
    String? error,
    AppReleaseInfo? availableUpdate,
  }) {
    if (config != null) {
      _attachConfig(config);
    }
    if (state != null) _state = state;
    if (repos != null) _repos = repos;
    if (health != null) _health = health;
    if (proposals != null) _proposals = proposals;
    _machineFilter = machineFilter;
    _error = error;
    _availableUpdate = availableUpdate;
    _initialized = true;
    notifyListeners();
  }

  /// Attaches an in-memory demo client for interactive preview without persisting.
  void attachDemoClient({
    required ConnectionConfig config,
    required HubClient client,
    required FleetState initialState,
    required List<RepoInfo> initialRepos,
  }) {
    _disposeClient();
    _config = config;
    _client = client;
    _state = initialState;
    _repos = initialRepos;
    _error = null;
    _initialized = true;
    _sseConnected = true;
    notifyListeners();
  }

  Future<void> pairWithCode({
    required String hubUrl,
    required String code,
    required String deviceName,
    String platform = 'mobile',
  }) async {
    _loading = true;
    _error = null;
    notifyListeners();
    try {
      final result = await _pairExchangeFn(
        hubUrl: hubUrl.trim(),
        code: code.trim(),
        name: deviceName.trim().isEmpty ? 'Pactory' : deviceName.trim(),
        platform: platform,
      );
      final cfg = ConnectionConfig(
        hubUrl: hubUrl.trim(),
        token: result.deviceToken,
        deviceId: result.deviceId,
        deviceName: deviceName.trim().isEmpty ? 'Pactory' : deviceName.trim(),
        authMode: AuthMode.paired,
      );
      _attachConfig(cfg);
      await _storage.save(cfg);
      try {
        _bootstrap = await _client!.bootstrap();
      } catch (_) {
        // Optional when connecting to older hub builds.
      }
      await refresh(bypassEtag: true, silent: true);
      unawaited(refreshRepos());
      unawaited(checkForUpdate(force: true));
      unawaited(syncPushToken(force: true));
      _startSse();
    } catch (e) {
      _error = _formatError(e);
      rethrow;
    } finally {
      _loading = false;
      notifyListeners();
    }
  }

  Future<void> connectDirect({
    required String hubUrl,
    required String token,
  }) async {
    _loading = true;
    _error = null;
    notifyListeners();
    final cfg = ConnectionConfig(
      hubUrl: hubUrl.trim(),
      token: token.trim(),
      authMode: AuthMode.direct,
    );
    final candidate = _clientFactory(cfg.normalizedHubUrl, cfg.token);
    try {
      final res = await candidate.fetchState(bypassEtag: true);
      _disposeClient();
      _config = cfg;
      _client = candidate;
      if (res.state != null) {
        _state = res.state!;
      }
      await _storage.save(cfg);
      try {
        _bootstrap = await _client!.bootstrap();
      } catch (_) {
        // Optional for direct token mode.
      }
      unawaited(refreshRepos());
      unawaited(checkForUpdate(force: true));
      _startSse();
    } catch (e) {
      candidate.dispose();
      _error = _formatError(e);
      rethrow;
    } finally {
      _loading = false;
      notifyListeners();
    }
  }

  Future<void> disconnect() async {
    _stopSse();
    _disposeClient();
    _config = null;
    _bootstrap = null;
    _state = const FleetState();
    _repos = const [];
    _health = null;
    _proposals = const [];
    _healthError = null;
    _machineFilter = null;
    _error = null;
    _availableUpdate = null;
    _updateBusy = false;
    _updateProgress = null;
    _updateMessage = null;
    _dismissedUpdateBuild = null;
    _lastUpdateCheckAt = null;
    _lastSyncedPushToken = null;
    _pendingNotificationTap = null;
    _draftAnnotations.clear();
    _optionImageCache.clear();
    await _storage.clear();
    notifyListeners();
  }

  void _attachConfig(ConnectionConfig cfg) {
    _disposeClient();
    _config = cfg;
    _client = _clientFactory(cfg.normalizedHubUrl, cfg.token);
  }

  void _disposeClient() {
    _stopSse();
    _client?.dispose();
    _client = null;
  }

  void _startSse() {
    if (!enableSse || _client == null) return;
    _stopSse();
    _sseSub = _client!
        .connectEvents(
          onStatus: (connected) {
            if (_sseConnected != connected) {
              _sseConnected = connected;
              notifyListeners();
            }
          },
        )
        .listen((event) {
          if (event == 'change') {
            unawaited(refresh(silent: true));
          }
        });
  }

  void _stopSse() {
    _sseSub?.cancel();
    _sseSub = null;
    _client?.stopEvents();
    _sseConnected = false;
  }

  void onAppResumed() {
    if (!isConnected) return;
    _startSse();
    unawaited(refresh(silent: true));
    unawaited(checkForUpdate());
    unawaited(syncPushToken());
  }

  Future<void> _initPush() async {
    try {
      await _pushService.initialize();
      _pushTokenSub ??= _pushService.onTokenRefresh.listen((token) {
        unawaited(syncPushToken(explicitToken: token, force: true));
      });
      _pushTapSub ??= _pushService.onNotificationTap.listen((target) {
        _pendingNotificationTap = target;
        if (isConnected) {
          unawaited(refresh(silent: true));
        }
        notifyListeners();
      });
    } catch (_) {
      // Never block app startup if push initialization fails.
    }
  }

  /// Registers or refreshes the device's FCM token on the Hub (paired mode only).
  Future<void> syncPushToken({
    String? explicitToken,
    bool force = false,
  }) async {
    final client = _client;
    final cfg = _config;
    if (client == null || cfg == null || cfg.authMode != AuthMode.paired) {
      return;
    }
    try {
      final token = explicitToken ?? await _pushService.getToken();
      if (token == null || token.isEmpty) return;
      if (!force && token == _lastSyncedPushToken) return;
      await client.updateDevice(pushToken: token);
      _lastSyncedPushToken = token;
    } catch (_) {
      // Non-fatal; will retry on next resume or token refresh.
    }
  }

  /// Checks Hub `/api/mobile/release` and compares build numbers against the
  /// installed Android package. Throttled to 2 minutes unless [force] is true.
  Future<void> checkForUpdate({bool force = false}) async {
    final client = _client;
    if (client == null || _updateBusy) return;
    final now = DateTime.now();
    if (!force &&
        _lastUpdateCheckAt != null &&
        now.difference(_lastUpdateCheckAt!) < const Duration(minutes: 2)) {
      return;
    }
    _lastUpdateCheckAt = now;
    try {
      final installed = await _otaUpdater.getInstalledVersion();
      if (installed != null &&
          (_installedVersion?.versionName != installed.versionName ||
              _installedVersion?.buildNumber != installed.buildNumber)) {
        _installedVersion = installed;
        notifyListeners();
      }
      if (installed == null) return;
      final latest = await client.fetchLatestRelease();
      if (latest == null) {
        if (_availableUpdate != null) {
          _availableUpdate = null;
          notifyListeners();
        }
        return;
      }
      if (latest.buildNumber > installed.buildNumber &&
          latest.buildNumber != _dismissedUpdateBuild) {
        _availableUpdate = latest;
        _updateMessage = null;
        notifyListeners();
      } else if (_availableUpdate != null &&
          latest.buildNumber <= installed.buildNumber) {
        _availableUpdate = null;
        notifyListeners();
      }
    } catch (_) {
      // Non-fatal: older hubs or transient network drops should never disrupt UI.
    }
  }

  void dismissAvailableUpdate() {
    if (_availableUpdate == null) return;
    _dismissedUpdateBuild = _availableUpdate!.buildNumber;
    _availableUpdate = null;
    _updateMessage = null;
    _updateProgress = null;
    notifyListeners();
  }

  /// Downloads the latest APK from the Hub with SHA-256 verification and
  /// launches Android's package installer.
  Future<OtaInstallOutcome> installAvailableUpdate() async {
    final cfg = _config;
    final release = _availableUpdate;
    if (cfg == null || release == null || _updateBusy) {
      return OtaInstallOutcome.unsupported;
    }
    _updateBusy = true;
    _updateProgress = 0;
    _updateMessage = null;
    notifyListeners();
    try {
      final path = release.downloadPath.startsWith('/')
          ? release.downloadPath
          : '/${release.downloadPath}';
      final url = '${cfg.normalizedHubUrl}$path';
      final outcome = await _otaUpdater.downloadAndInstall(
        url: url,
        token: cfg.token,
        sha256: release.sha256,
        onProgress: (pct) {
          if (_updateProgress != pct) {
            _updateProgress = pct;
            notifyListeners();
          }
        },
      );
      if (outcome == OtaInstallOutcome.permissionRequired) {
        _updateMessage =
            'Enable "Install unknown apps" for Pactory, then tap Install again.';
      }
      return outcome;
    } catch (e) {
      _updateMessage = _formatError(e);
      rethrow;
    } finally {
      _updateBusy = false;
      _updateProgress = null;
      notifyListeners();
    }
  }

  void onAppPaused() {
    _stopSse();
    notifyListeners();
  }

  Future<void> setMachineFilter(String? machineId) async {
    final normalized =
        (machineId == null || machineId.isEmpty) ? null : machineId;
    if (_machineFilter == normalized) return;
    _machineFilter = normalized;
    notifyListeners();
    await refresh(bypassEtag: true);
  }

  Future<void> refresh({bool bypassEtag = false, bool silent = false}) async {
    final client = _client;
    if (client == null) return;
    if (!silent) {
      _loading = true;
      _error = null;
      notifyListeners();
    }
    try {
      final res = await client.fetchState(
        machineId: _machineFilter,
        bypassEtag: bypassEtag,
      );
      if (!res.notModified && res.state != null) {
        _state = res.state!;
      }
      _error = null;
    } catch (e) {
      _error = _formatError(e);
    } finally {
      if (!silent) {
        _loading = false;
      }
      notifyListeners();
    }
  }

  Future<void> refreshRepos() async {
    final client = _client;
    if (client == null) return;
    try {
      _repos = await client.fetchRepos();
      notifyListeners();
    } catch (_) {
      // Non-fatal; Launch Sheet still allows manual repo entry.
    }
  }

  Future<T> _runAction<T>(Future<T> Function(HubClient client) action) async {
    final client = _client;
    if (client == null) {
      throw const HubApiException(
        statusCode: 0,
        error: 'not_connected',
        message: 'Connect to a Fleet Hub first.',
      );
    }
    _actionBusy = true;
    _error = null;
    notifyListeners();
    try {
      final result = await action(client);
      await refresh(bypassEtag: true, silent: true);
      return result;
    } catch (e) {
      _error = _formatError(e);
      rethrow;
    } finally {
      _actionBusy = false;
      notifyListeners();
    }
  }

  Future<void> answerEscalation(
    String itemId,
    String text, {
    String? machineId,
    List<DraftAnnotation>? annotations,
  }) async {
    final effectiveAnns = annotations ?? draftAnnotationsFor(itemId);
    await _runAction(
      (c) => c.answerEscalation(
        itemId,
        text,
        machineId: machineId,
        annotations: effectiveAnns,
      ),
    );
    _draftAnnotations.remove(itemId);
    notifyListeners();
  }

  Future<void> discussEscalation(
    String itemId,
    String text, {
    String? machineId,
    List<DraftAnnotation>? annotations,
  }) async {
    final effectiveAnns = annotations ?? draftAnnotationsFor(itemId);
    await _runAction(
      (c) => c.discussEscalation(
        itemId,
        text,
        machineId: machineId,
        annotations: effectiveAnns,
      ),
    );
    _draftAnnotations.remove(itemId);
    notifyListeners();
  }

  Future<void> closeEscalation(
    String itemId, {
    String? reason,
    String? machineId,
  }) => _runAction(
    (c) => c.closeEscalation(itemId, reason: reason, machineId: machineId),
  );

  Future<Map<String, dynamic>> launchMission({
    required String machineId,
    String ticket = '',
    String groupName = '',
    String prompt = '',
    required String repo,
    String baseBranch = '',
    bool autopilot = false,
    String mode = 'normal',
  }) => _runAction(
    (c) => c.launchMission(
      machineId: machineId,
      ticket: ticket,
      groupName: groupName,
      prompt: prompt,
      repo: repo,
      baseBranch: baseBranch,
      autopilot: autopilot,
      mode: mode,
    ),
  );

  Future<void> transferMission(
    String slug,
    String missionId, {
    required String toMachineId,
    String? fromMachineId,
  }) => _runAction(
    (c) => c.transferMission(
      slug,
      missionId,
      toMachineId: toMachineId,
      fromMachineId: fromMachineId,
    ),
  );

  Future<void> retryMission(
    String slug,
    String missionId, {
    String stage = 'current',
    String? machineId,
  }) => _runAction(
    (c) => c.retryMission(
      slug,
      missionId,
      stage: stage,
      machineId: machineId,
    ),
  );

  Future<void> fixMission(
    String slug,
    String missionId, {
    required String text,
    String? machineId,
  }) => _runAction(
    (c) => c.fixMission(
      slug,
      missionId,
      text: text,
      machineId: machineId,
    ),
  );

  Future<void> messageMission(
    String slug,
    String missionId, {
    required String text,
    String mode = 'ask',
    String? machineId,
  }) => _runAction(
    (c) => c.messageMission(
      slug,
      missionId,
      text: text,
      mode: mode,
      machineId: machineId,
    ),
  );

  Future<void> missionAction(
    String slug,
    String missionId, {
    required String action,
    String method = 'squash',
    String? reason,
    String? machineId,
  }) => _runAction(
    (c) => c.missionAction(
      slug,
      missionId,
      action: action,
      method: method,
      reason: reason,
      machineId: machineId,
    ),
  );

  Future<void> setMachineDrain(
    String machineId, {
    required bool draining,
    bool checkpoint = false,
  }) => _runAction(
    (c) => c.setMachineDrain(
      machineId,
      draining: draining,
      checkpoint: checkpoint,
    ),
  );

  Future<void> assignQueuedMission(String queueId, {String? machineId}) =>
      _runAction((c) => c.assignQueuedMission(queueId, machineId: machineId));

  Future<void> cancelQueuedMission(String queueId) =>
      _runAction((c) => c.cancelQueuedMission(queueId));

  Future<void> updateScheduler({
    bool? enabled,
    String? policy,
    int? defaultMaxMissions,
    String? preferredMachineId,
  }) => _runAction(
    (c) => c.updateScheduler(
      enabled: enabled,
      policy: policy,
      defaultMaxMissions: defaultMaxMissions,
      preferredMachineId: preferredMachineId,
    ),
  );

  Future<MissionDetail> fetchMissionDetail(
    String slug,
    String missionId, {
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchMissionDetail(slug, missionId, machineId: machineId);
  }

  Future<ArtifactContent> fetchMissionArtifact(
    String slug,
    String missionId,
    int index, {
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchMissionArtifact(
      slug,
      missionId,
      index,
      machineId: machineId,
    );
  }

  Future<EpicDetail> fetchEpicDetail(
    String slug,
    String epicId, {
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchEpicDetail(slug, epicId, machineId: machineId);
  }

  Future<ArtifactContent> fetchEpicArtifact(
    String slug,
    String epicId,
    int index, {
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchEpicArtifact(
      slug,
      epicId,
      index,
      machineId: machineId,
    );
  }

  Future<void> setEpicAutopilot(
    String slug,
    String epicId, {
    required bool autopilot,
    String? machineId,
  }) => _runAction(
    (c) => c.setEpicAutopilot(
      slug,
      epicId,
      autopilot: autopilot,
      machineId: machineId,
    ),
  );

  Future<void> regroupEpic(
    String slug,
    String epicId, {
    String? machineId,
  }) => _runAction(
    (c) => c.regroupEpic(
      slug,
      epicId,
      machineId: machineId,
    ),
  );

  Future<Map<String, dynamic>> toggleItemChecklist(
    String itemId, {
    required int lineIndex,
    required bool checked,
    required String baseSha256,
    String? machineId,
  }) async {
    final client = _client;
    if (client == null) {
      throw const HubApiException(
        statusCode: 0,
        error: 'not_connected',
        message: 'Not connected to Hub',
      );
    }
    final res = await client.toggleItemChecklist(
      itemId,
      lineIndex: lineIndex,
      checked: checked,
      baseSha256: baseSha256,
      machineId: machineId,
    );
    unawaited(refresh(silent: true));
    return res;
  }

  Future<Map<String, dynamic>> updateItemTriage(
    String itemId, {
    String? triageStatus,
    bool? pinned,
    String? machineId,
  }) async {
    final client = _client;
    if (client == null) {
      throw const HubApiException(
        statusCode: 0,
        error: 'not_connected',
        message: 'Not connected to Hub',
      );
    }
    final res = await client.updateItemTriage(
      itemId,
      triageStatus: triageStatus,
      pinned: pinned,
      machineId: machineId,
    );
    unawaited(refresh(silent: true));
    return res;
  }

  Future<ItemDetailMeta> fetchItemDetailMeta(
    String itemId, {
    String version = 'current',
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchItemDetailMeta(
      itemId,
      version: version,
      machineId: machineId,
    );
  }

  Future<ArtifactContent> fetchItemDetail(
    String itemId, {
    String? version,
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchItemDetail(
      itemId,
      version: version,
      machineId: machineId,
    );
  }

  Future<GuidedReviewResponse> fetchItemGuidedReview(
    String itemId, {
    String version = 'current',
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchItemGuidedReview(
      itemId,
      version: version,
      machineId: machineId,
    );
  }

  Future<Uint8List> fetchOptionImage(
    String itemId,
    int index, {
    String? machineId,
  }) async {
    final cacheKey = '$itemId:$index:${machineId ?? ''}';
    final cached = _optionImageCache[cacheKey];
    if (cached != null) return cached;
    final client = _client;
    if (client == null) {
      throw const HubApiException(
        statusCode: 0,
        error: 'not_connected',
        message: 'Not connected to Hub',
      );
    }
    final bytes = await client.fetchOptionImage(
      itemId,
      index,
      machineId: machineId,
    );
    _optionImageCache[cacheKey] = bytes;
    return bytes;
  }

  Future<void> clearNotice(String noticeId, {String? machineId}) => _runAction(
    (c) => c.clearNotice(noticeId, machineId: machineId),
  );

  Future<void> sendCoordinatorMessage(String text, {String? machineId}) =>
      _runAction(
        (c) => c.sendCoordinatorMessage(text, machineId: machineId),
      );

  Future<int> clearNotices(List<NoticeInfo> notices) async {
    final client = _client;
    if (client == null) {
      throw const HubApiException(
        statusCode: 0,
        error: 'not_connected',
        message: 'Connect to a Fleet Hub first.',
      );
    }
    if (notices.isEmpty) return 0;
    _actionBusy = true;
    _error = null;
    notifyListeners();
    var cleared = 0;
    try {
      for (final n in notices) {
        try {
          await client.clearNotice(n.id, machineId: n.machineId);
          cleared++;
        } catch (_) {
          // Best-effort bulk clear; continue clearing remaining notices.
        }
      }
      await refresh(bypassEtag: true, silent: true);
      return cleared;
    } finally {
      _actionBusy = false;
      notifyListeners();
    }
  }

  Future<LinearListResult> fetchLinearList({
    String filter = 'assigned',
    String team = '',
    int limit = 30,
    bool refresh = false,
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchLinearList(
      filter: filter,
      team: team,
      limit: limit,
      refresh: refresh,
      machineId: machineId ?? _machineFilter,
    );
  }

  Future<LinearListResult> searchLinearIssues(
    String query, {
    int limit = 20,
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.searchLinearIssues(
      query,
      limit: limit,
      machineId: machineId ?? _machineFilter,
    );
  }

  Future<LinearIssueDetail> fetchLinearIssue(
    String id, {
    bool refresh = false,
    String? machineId,
  }) {
    final client = _client;
    if (client == null) {
      return Future.error(
        const HubApiException(
          statusCode: 0,
          error: 'not_connected',
          message: 'Not connected to Hub',
        ),
      );
    }
    return client.fetchLinearIssue(
      id,
      refresh: refresh,
      machineId: machineId ?? _machineFilter,
    );
  }

  Future<void> refreshHealth({bool silent = false}) async {
    final client = _client;
    if (client == null) return;
    if (!silent) {
      _healthLoading = true;
      _healthError = null;
      notifyListeners();
    }
    try {
      final results = await Future.wait<dynamic>([
        client.fetchHealth(machineId: _machineFilter),
        client.fetchProposals(machineId: _machineFilter).catchError(
          (_) => const <ProposalItem>[],
        ),
      ]);
      _health = results[0] as HealthData;
      _proposals = results[1] as List<ProposalItem>;
      _healthError = null;
    } catch (e) {
      _healthError = _formatError(e);
    } finally {
      _healthLoading = false;
      notifyListeners();
    }
  }

  Future<void> decideProposal(
    String proposalId,
    String decision, {
    String? note,
  }) async {
    await _runAction(
      (c) => c.decideProposal(proposalId, decision, note: note),
    );
    await refreshHealth(silent: true);
  }

  Future<void> setMetricField(
    String lineId,
    String field,
    dynamic value,
  ) async {
    await _runAction((c) => c.setMetricField(lineId, field, value));
    await refreshHealth(silent: true);
  }

  static String _formatError(Object err) {
    if (err is HubApiException) {
      return err.message != null && err.message!.isNotEmpty
          ? '${err.error}: ${err.message}'
          : '${err.error} (HTTP ${err.statusCode})';
    }
    return err.toString();
  }

  @override
  void dispose() {
    _pushTokenSub?.cancel();
    _pushTapSub?.cancel();
    if (_ownsPushService) {
      _pushService.dispose();
    }
    _disposeClient();
    super.dispose();
  }
}
