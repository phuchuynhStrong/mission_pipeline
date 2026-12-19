import 'dart:async';
import 'dart:convert';
import 'dart:io' show HttpException, SocketException;
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../models/fleet_models.dart';

class HubApiException implements Exception {
  const HubApiException({
    required this.statusCode,
    required this.error,
    this.message,
  });

  final int statusCode;
  final String error;
  final String? message;

  @override
  String toString() {
    if (message != null && message!.isNotEmpty) {
      return 'HubApiException($statusCode, $error): $message';
    }
    return 'HubApiException($statusCode, $error)';
  }
}

class StateFetchResult {
  const StateFetchResult({
    required this.notModified,
    this.state,
    this.etag,
  });

  final bool notModified;
  final FleetState? state;
  final String? etag;
}

class ArtifactContent {
  const ArtifactContent({
    required this.content,
    required this.isHtml,
    required this.contentType,
    this.bytes,
    this.filename,
    this.detailVersion,
    this.stale = false,
    this.snapshotAvailable = false,
  });

  final String content;
  final bool isHtml;
  final String contentType;
  final Uint8List? bytes;
  final String? filename;
  final String? detailVersion;
  final bool stale;
  final bool snapshotAvailable;

  bool get isImage => contentType.toLowerCase().startsWith('image/');
}

/// HTTP & SSE client for the Cloud Fleet Hub API.
class HubClient {
  HubClient({
    required String baseUrl,
    required this.token,
    http.Client? httpClient,
    this.requestTimeout = const Duration(seconds: 20),
    this.sseReconnectBase = const Duration(seconds: 2),
  }) : baseUrl = _normalizeBaseUrl(baseUrl),
       _http = httpClient ?? http.Client(),
       _sseHttp = httpClient ?? http.Client(),
       _ownsClient = httpClient == null;

  final String baseUrl;
  final String token;
  final http.Client _http;
  final http.Client _sseHttp;
  final bool _ownsClient;
  final Duration requestTimeout;
  final Duration sseReconnectBase;

  final Map<String, String> _stateEtags = {};

  StreamController<String>? _sseController;
  StreamSubscription<String>? _sseLineSub;
  Timer? _sseReconnectTimer;
  bool _sseActive = false;
  int _sseAttempt = 0;

  static String _normalizeBaseUrl(String raw) {
    final trimmed = raw.trim();
    return trimmed.endsWith('/')
        ? trimmed.substring(0, trimmed.length - 1)
        : trimmed;
  }

  Map<String, String> _authHeaders({bool jsonBody = false, String? etag}) {
    final headers = <String, String>{
      'Authorization': 'Bearer $token',
      'X-Inbox-Token': token,
      'Accept': 'application/json',
    };
    if (jsonBody) {
      headers['Content-Type'] = 'application/json; charset=utf-8';
    }
    if (etag != null && etag.isNotEmpty) {
      headers['If-None-Match'] = etag;
    }
    return headers;
  }

  Uri _uri(String path, [Map<String, String>? queryParameters]) {
    final raw = Uri.parse('$baseUrl$path');
    if (queryParameters == null || queryParameters.isEmpty) return raw;
    return raw.replace(
      queryParameters: {...raw.queryParameters, ...queryParameters},
    );
  }

  /// Exchanges a short-lived 8-char pairing code for a per-device Bearer token.
  static Future<PairExchangeResult> pairExchange({
    required String hubUrl,
    required String code,
    required String name,
    required String platform,
    String? pushToken,
    http.Client? httpClient,
    Duration timeout = const Duration(seconds: 15),
  }) async {
    final client = httpClient ?? http.Client();
    final owns = httpClient == null;
    try {
      final base = _normalizeBaseUrl(hubUrl);
      final uri = Uri.parse('$base/api/mobile/pair/exchange');
      final body = <String, dynamic>{
        'code': code.trim(),
        'name': name.trim(),
        'platform': platform.trim(),
        if (pushToken != null && pushToken.isNotEmpty) 'push_token': pushToken,
      };
      final response = await client
          .post(
            uri,
            headers: const {
              'Content-Type': 'application/json; charset=utf-8',
              'Accept': 'application/json',
            },
            body: jsonEncode(body),
          )
          .timeout(timeout);
      final decoded = _decodeJsonResponse(response);
      final result = PairExchangeResult.fromJson(decoded);
      if (result.deviceToken.isEmpty) {
        throw const HubApiException(
          statusCode: 500,
          error: 'missing_device_token',
          message: 'Hub did not return a device_token',
        );
      }
      return result;
    } finally {
      if (owns) client.close();
    }
  }

  Future<BootstrapInfo> bootstrap() async {
    final response = await _get(
      _uri('/api/mobile/bootstrap'),
      headers: _authHeaders(),
    );
    return BootstrapInfo.fromJson(_decodeJsonResponse(response));
  }

  /// Updates the authenticated paired device record on the Hub (e.g. FCM token).
  Future<void> updateDevice({
    String? pushToken,
    String? name,
    Map<String, dynamic>? prefs,
  }) async {
    final body = <String, dynamic>{
      'push_token': ?pushToken,
      if (name != null && name.trim().isNotEmpty) 'name': name.trim(),
      'prefs': ?prefs,
    };
    if (body.isEmpty) return;
    final response = await _http
        .post(
          _uri('/api/mobile/devices/me'),
          headers: _authHeaders(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(requestTimeout);
    _decodeJsonResponse(response);
  }

  /// Fetches latest self-hosted Android APK release metadata, or null if none.
  Future<AppReleaseInfo?> fetchLatestRelease() async {
    final response = await _get(
      _uri('/api/mobile/release'),
      headers: _authHeaders(),
    );
    if (response.statusCode == 404 || response.statusCode == 501) return null;
    final decoded = _decodeJsonResponse(response);
    final raw = decoded['release'];
    if (raw is! Map) return null;
    final info = AppReleaseInfo.fromJson(
      raw.map((k, v) => MapEntry(k.toString(), v)),
    );
    if (info.version.isEmpty || info.buildNumber <= 0) return null;
    return info;
  }

  Future<StateFetchResult> fetchState({
    String? machineId,
    bool bypassEtag = false,
  }) async {
    final key = (machineId == null || machineId.isEmpty) ? '__all__' : machineId;
    final query = (machineId != null && machineId.isNotEmpty)
        ? {'machine': machineId}
        : null;
    final etag = bypassEtag ? null : _stateEtags[key];
    final response = await _get(
      _uri('/api/state', query),
      headers: _authHeaders(etag: etag),
    );

    if (response.statusCode == 304) {
      return StateFetchResult(notModified: true, etag: etag);
    }

    final decoded = _decodeJsonResponse(response);
    final nextEtag = response.headers['etag'];
    if (nextEtag != null && nextEtag.isNotEmpty) {
      _stateEtags[key] = nextEtag;
    }
    return StateFetchResult(
      notModified: false,
      state: FleetState.fromJson(decoded),
      etag: nextEtag,
    );
  }

  void clearEtagCache() {
    _stateEtags.clear();
  }

  Future<MissionDetail> fetchMissionDetail(
    String slug,
    String missionId, {
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    final query = (machineId != null && machineId.isNotEmpty)
        ? {'machine': machineId}
        : null;
    final response = await _get(
      _uri('/api/missions/$encodedSlug/$encodedId', query),
      headers: _authHeaders(),
    );
    return MissionDetail.fromJson(_decodeJsonResponse(response));
  }

  Future<ArtifactContent> fetchMissionArtifact(
    String slug,
    String missionId,
    int index, {
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    final query = <String, String>{
      'idx': index.toString(),
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/missions/$encodedSlug/$encodedId/artifact', query),
      headers: _authHeaders(),
    );
    return _decodeArtifactResponse(response);
  }

  Future<EpicDetail> fetchEpicDetail(
    String slug,
    String epicId, {
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(epicId);
    final query = (machineId != null && machineId.isNotEmpty)
        ? {'machine': machineId}
        : null;
    final response = await _get(
      _uri('/api/epics/$encodedSlug/$encodedId', query),
      headers: _authHeaders(),
    );
    return EpicDetail.fromJson(_decodeJsonResponse(response));
  }

  Future<ArtifactContent> fetchEpicArtifact(
    String slug,
    String epicId,
    int index, {
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(epicId);
    final query = <String, String>{
      'idx': index.toString(),
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/epics/$encodedSlug/$encodedId/artifact', query),
      headers: _authHeaders(),
    );
    return _decodeArtifactResponse(response);
  }

  Future<Map<String, dynamic>> setEpicAutopilot(
    String slug,
    String epicId, {
    required bool autopilot,
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(epicId);
    return _postJson('/api/epics/$encodedSlug/$encodedId/autopilot', {
      'autopilot': autopilot,
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> regroupEpic(
    String slug,
    String epicId, {
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(epicId);
    return _postJson('/api/epics/$encodedSlug/$encodedId/regroup', {
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<ItemDetailMeta> fetchItemDetailMeta(
    String itemId, {
    String version = 'current',
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final query = <String, String>{
      'meta': '1',
      'version': version == 'sent' ? 'sent' : 'current',
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/items/$encodedId/detail', query),
      headers: _authHeaders(),
    );
    return ItemDetailMeta.fromJson(_decodeJsonResponse(response));
  }

  Future<ArtifactContent> fetchItemDetail(
    String itemId, {
    String? version,
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final query = <String, String>{
      if (version != null && version.isNotEmpty)
        'version': version == 'sent' ? 'sent' : 'current',
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/items/$encodedId/detail', query.isEmpty ? null : query),
      headers: _authHeaders(),
    );
    return _decodeArtifactResponse(response);
  }

  Future<GuidedReviewResponse> fetchItemGuidedReview(
    String itemId, {
    String version = 'current',
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final query = <String, String>{
      'version': version == 'sent' ? 'sent' : 'current',
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/items/$encodedId/guided-review', query),
      headers: _authHeaders(),
    );
    return GuidedReviewResponse.fromJson(_decodeJsonResponse(response));
  }

  Future<Uint8List> fetchOptionImage(
    String itemId,
    int index, {
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final query = <String, String>{
      'idx': index.toString(),
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/items/$encodedId/option-image', query),
      headers: _authHeaders(),
    );
    if (response.statusCode < 200 || response.statusCode >= 300) {
      _decodeJsonResponse(response);
    }
    return response.bodyBytes;
  }

  Future<Map<String, dynamic>> toggleItemChecklist(
    String itemId, {
    required int lineIndex,
    required bool checked,
    required String baseSha256,
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    return _postJson('/api/items/$encodedId/checklist-toggle', {
      'line_index': lineIndex,
      'checked': checked,
      'base_sha256': baseSha256,
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> editItemDetail(
    String itemId, {
    required String content,
    required String baseSha256,
    String? note,
    String action = 'save',
    List<DraftAnnotation> annotations = const [],
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    return _postJson('/api/items/$encodedId/detail-edit', {
      'content': content,
      'base_sha256': baseSha256,
      'action': action,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      if (annotations.isNotEmpty)
        'annotations': annotations.map((a) => a.toJson()).toList(growable: false),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> updateItemTriage(
    String itemId, {
    String? triageStatus,
    bool? pinned,
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final payload = <String, dynamic>{
      'triage_status': ?triageStatus,
      'pinned': ?pinned,
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    };
    final response = await _http
        .patch(
          _uri('/api/items/$encodedId/triage'),
          headers: _authHeaders(jsonBody: true),
          body: jsonEncode(payload),
        )
        .timeout(requestTimeout);
    return _decodeJsonResponse(response);
  }

  Future<Map<String, dynamic>> answerEscalation(
    String itemId,
    String text, {
    String? machineId,
    List<DraftAnnotation> annotations = const [],
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final trimmed = text.trim();
    final effectiveText = trimmed.isNotEmpty
        ? trimmed
        : (annotations.isNotEmpty
            ? 'See ${annotations.length} inline annotation${annotations.length == 1 ? '' : 's'}'
            : '');
    return _postJson('/api/items/$encodedId/answer', {
      'text': effectiveText,
      if (annotations.isNotEmpty)
        'annotations': annotations.map((a) => a.toJson()).toList(growable: false),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> discussEscalation(
    String itemId,
    String text, {
    String? machineId,
    List<DraftAnnotation> annotations = const [],
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    final trimmed = text.trim();
    final effectiveText = trimmed.isNotEmpty
        ? trimmed
        : (annotations.isNotEmpty
            ? 'See ${annotations.length} inline annotation${annotations.length == 1 ? '' : 's'}'
            : '');
    return _postJson('/api/items/$encodedId/discuss', {
      'text': effectiveText,
      if (annotations.isNotEmpty)
        'annotations': annotations.map((a) => a.toJson()).toList(growable: false),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> closeEscalation(
    String itemId, {
    String? reason,
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(itemId);
    return _postJson('/api/items/$encodedId/close', {
      if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> launchMission({
    required String machineId,
    String ticket = '',
    String groupName = '',
    String prompt = '',
    required String repo,
    String baseBranch = '',
    bool autopilot = false,
    String mode = 'normal',
  }) async {
    return _postJson('/api/launch', {
      'machine_id': machineId,
      'ticket': ticket.trim(),
      if (groupName.trim().isNotEmpty) 'group_name': groupName.trim(),
      'prompt': prompt.trim(),
      'repo': repo.trim(),
      'base_branch': baseBranch.trim(),
      'autopilot': autopilot,
      'mode': mode,
    });
  }

  Future<Map<String, dynamic>> transferMission(
    String slug,
    String missionId, {
    required String toMachineId,
    String? fromMachineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    return _postJson('/api/missions/$encodedSlug/$encodedId/transfer', {
      'to_machine_id': toMachineId,
      if (fromMachineId != null && fromMachineId.isNotEmpty)
        'from_machine_id': fromMachineId,
    });
  }

  Future<Map<String, dynamic>> retryMission(
    String slug,
    String missionId, {
    String stage = 'current',
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    return _postJson('/api/missions/$encodedSlug/$encodedId/retry', {
      'stage': stage,
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> fixMission(
    String slug,
    String missionId, {
    required String text,
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    return _postJson('/api/missions/$encodedSlug/$encodedId/fix', {
      'text': text.trim(),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> messageMission(
    String slug,
    String missionId, {
    required String text,
    String mode = 'ask',
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    return _postJson('/api/missions/$encodedSlug/$encodedId/message', {
      'text': text.trim(),
      'mode': mode == 'instruct' ? 'instruct' : 'ask',
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> missionAction(
    String slug,
    String missionId, {
    required String action,
    String method = 'squash',
    String? reason,
    String? machineId,
  }) async {
    final encodedSlug = Uri.encodeComponent(slug);
    final encodedId = Uri.encodeComponent(missionId);
    return _postJson('/api/missions/$encodedSlug/$encodedId/action', {
      'action': action,
      if (action == 'merge') 'method': method,
      if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> setMachineDrain(
    String machineId, {
    required bool draining,
    bool checkpoint = false,
  }) async {
    final encodedId = Uri.encodeComponent(machineId);
    return _postJson('/api/fleet/machines/$encodedId/drain', {
      'draining': draining,
      'checkpoint': checkpoint,
    });
  }

  Future<Map<String, dynamic>> assignQueuedMission(
    String queueId, {
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(queueId);
    return _postJson('/api/fleet/queue/$encodedId/assign', {
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> cancelQueuedMission(String queueId) async {
    final encodedId = Uri.encodeComponent(queueId);
    return _postJson('/api/fleet/queue/$encodedId/cancel', const {});
  }

  Future<Map<String, dynamic>> updateScheduler({
    bool? enabled,
    String? policy,
    int? defaultMaxMissions,
    String? preferredMachineId,
  }) async {
    final body = <String, dynamic>{};
    if (enabled != null) body['enabled'] = enabled;
    if (policy != null) body['policy'] = policy;
    if (defaultMaxMissions != null) {
      body['default_max_missions'] = defaultMaxMissions;
    }
    if (preferredMachineId != null) {
      body['preferred_machine_id'] = preferredMachineId;
    }
    return _postJson('/api/fleet/scheduler', body);
  }

  Future<List<RepoInfo>> fetchRepos() async {
    final response = await _get(_uri('/api/repos'), headers: _authHeaders());
    final decoded = _decodeJsonResponse(response);
    final raw = decoded['repos'];
    if (raw is! List) return const [];
    return raw.map(RepoInfo.fromJson).toList(growable: false);
  }

  Future<Map<String, dynamic>> clearNotice(
    String noticeId, {
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(noticeId);
    return _postJson('/api/notices/$encodedId/clear', {
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<Map<String, dynamic>> sendCoordinatorMessage(
    String text, {
    String? machineId,
  }) async {
    return _postJson('/api/coordinator/chat', {
      'text': text.trim(),
      if (machineId != null && machineId.isNotEmpty) 'machine_id': machineId,
    });
  }

  Future<LinearListResult> fetchLinearList({
    String filter = 'assigned',
    String team = '',
    int limit = 30,
    bool refresh = false,
    String? machineId,
  }) async {
    final query = <String, String>{
      'filter': filter,
      'limit': limit.toString(),
      if (team.trim().isNotEmpty) 'team': team.trim(),
      if (refresh) 'refresh': '1',
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/linear/list', query),
      headers: _authHeaders(),
      timeout: const Duration(seconds: 30),
    );
    return LinearListResult.fromJson(_decodeJsonResponse(response));
  }

  Future<LinearListResult> searchLinearIssues(
    String queryText, {
    int limit = 20,
    String? machineId,
  }) async {
    final query = <String, String>{
      'q': queryText.trim(),
      'limit': limit.toString(),
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/linear/search', query),
      headers: _authHeaders(),
      timeout: const Duration(seconds: 30),
    );
    return LinearListResult.fromJson(_decodeJsonResponse(response));
  }

  Future<LinearIssueDetail> fetchLinearIssue(
    String id, {
    bool refresh = false,
    String? machineId,
  }) async {
    final encodedId = Uri.encodeComponent(id.trim());
    final query = <String, String>{
      if (refresh) 'refresh': '1',
      if (machineId != null && machineId.isNotEmpty) 'machine': machineId,
    };
    final response = await _get(
      _uri('/api/linear/issue/$encodedId', query.isEmpty ? null : query),
      headers: _authHeaders(),
      timeout: const Duration(seconds: 30),
    );
    return LinearIssueDetail.fromJson(_decodeJsonResponse(response));
  }

  Future<HealthData> fetchHealth({String? machineId}) async {
    final query = (machineId != null && machineId.isNotEmpty)
        ? {'machine': machineId}
        : null;
    final response = await _get(
      _uri('/api/health', query),
      headers: _authHeaders(),
    );
    return HealthData.fromJson(_decodeJsonResponse(response));
  }

  Future<List<ProposalItem>> fetchProposals({String? machineId}) async {
    final query = (machineId != null && machineId.isNotEmpty)
        ? {'machine': machineId}
        : null;
    final response = await _get(
      _uri('/api/proposals', query),
      headers: _authHeaders(),
    );
    final decoded = _decodeJsonResponse(response);
    final raw = decoded['proposals'];
    if (raw is! List) return const [];
    return raw.map(ProposalItem.fromJson).toList(growable: false);
  }

  Future<Map<String, dynamic>> setMetricField(
    String lineId,
    String field,
    dynamic value,
  ) async {
    final encodedId = Uri.encodeComponent(lineId);
    return _postJson('/api/metrics/$encodedId/set', {
      'field': field,
      'value': value,
    });
  }

  Future<Map<String, dynamic>> decideProposal(
    String proposalId,
    String decision, {
    String? note,
  }) async {
    final encodedId = Uri.encodeComponent(proposalId);
    return _postJson('/api/proposals/$encodedId/decide', {
      'decision': decision,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
    });
  }

  /// Opens a foreground SSE stream to `/api/events` with automatic reconnect.
  /// Emits event names (e.g. `'change'`) whenever the Hub notifies of updates.
  Stream<String> connectEvents({void Function(bool connected)? onStatus}) {
    stopEvents();
    _sseActive = true;
    _sseAttempt = 0;
    _sseController = StreamController<String>.broadcast();
    _openSseLoop(onStatus: onStatus);
    return _sseController!.stream;
  }

  Future<void> _openSseLoop({void Function(bool connected)? onStatus}) async {
    if (!_sseActive) return;
    try {
      final request = http.Request('GET', _uri('/api/events'))
        ..headers.addAll({
          'Authorization': 'Bearer $token',
          'X-Inbox-Token': token,
          'Accept': 'text/event-stream',
          'Cache-Control': 'no-cache',
        });
      final streamed = await _sseHttp.send(request).timeout(requestTimeout);
      if (!_sseActive) return;
      if (streamed.statusCode < 200 || streamed.statusCode >= 300) {
        onStatus?.call(false);
        _scheduleSseReconnect(onStatus: onStatus);
        return;
      }
      _sseAttempt = 0;
      onStatus?.call(true);

      String currentEvent = 'message';
      _sseLineSub = streamed.stream
          .transform(utf8.decoder)
          .transform(const LineSplitter())
          .listen(
            (line) {
              if (!_sseActive) return;
              if (line.isEmpty) {
                if (currentEvent == 'change') {
                  _sseController?.add('change');
                }
                currentEvent = 'message';
                return;
              }
              if (line.startsWith(':')) return;
              if (line.startsWith('event:')) {
                currentEvent = line.substring(6).trim();
              }
            },
            onError: (_) {
              onStatus?.call(false);
              _scheduleSseReconnect(onStatus: onStatus);
            },
            onDone: () {
              onStatus?.call(false);
              _scheduleSseReconnect(onStatus: onStatus);
            },
            cancelOnError: true,
          );
    } catch (_) {
      onStatus?.call(false);
      _scheduleSseReconnect(onStatus: onStatus);
    }
  }

  void _scheduleSseReconnect({void Function(bool connected)? onStatus}) {
    if (!_sseActive) return;
    _sseReconnectTimer?.cancel();
    _sseAttempt++;
    final multiplier = _sseAttempt.clamp(1, 6);
    final delay = Duration(
      milliseconds: sseReconnectBase.inMilliseconds * multiplier,
    );
    _sseReconnectTimer = Timer(delay, () {
      _openSseLoop(onStatus: onStatus);
    });
  }

  void stopEvents() {
    _sseActive = false;
    _sseReconnectTimer?.cancel();
    _sseReconnectTimer = null;
    _sseLineSub?.cancel();
    _sseLineSub = null;
    if (_sseController != null && !_sseController!.isClosed) {
      _sseController!.close();
    }
    _sseController = null;
  }

  void dispose() {
    stopEvents();
    if (_ownsClient) {
      _http.close();
      _sseHttp.close();
    }
  }

  /// Idempotent GET with a single retry on transient socket/connection aborts
  /// (e.g. stale keep-alive sockets after Android backgrounding or VPN/5G switch).
  Future<http.Response> _get(
    Uri uri, {
    Map<String, String>? headers,
    Duration? timeout,
  }) async {
    final limit = timeout ?? requestTimeout;
    try {
      return await _http.get(uri, headers: headers).timeout(limit);
    } on http.ClientException {
      await Future<void>.delayed(const Duration(milliseconds: 150));
      return await _http.get(uri, headers: headers).timeout(limit);
    } on SocketException {
      await Future<void>.delayed(const Duration(milliseconds: 150));
      return await _http.get(uri, headers: headers).timeout(limit);
    } on HttpException {
      await Future<void>.delayed(const Duration(milliseconds: 150));
      return await _http.get(uri, headers: headers).timeout(limit);
    }
  }

  Future<Map<String, dynamic>> _postJson(
    String path,
    Map<String, dynamic> body,
  ) async {
    final response = await _http
        .post(
          _uri(path),
          headers: _authHeaders(jsonBody: true),
          body: jsonEncode(body),
        )
        .timeout(requestTimeout);
    return _decodeJsonResponse(response);
  }

  static Map<String, dynamic> _decodeJsonResponse(http.Response response) {
    Map<String, dynamic> decoded = const {};
    if (response.body.trim().isNotEmpty) {
      try {
        final raw = jsonDecode(response.body);
        if (raw is Map<String, dynamic>) {
          decoded = raw;
        } else if (raw is Map) {
          decoded = raw.map((k, v) => MapEntry(k.toString(), v));
        }
      } catch (_) {
        // Non-JSON error body handled below.
      }
    }

    if (response.statusCode >= 200 && response.statusCode < 300) {
      return decoded;
    }

    final error = (decoded['error'] ?? decoded['reason'] ?? 'http_${response.statusCode}')
        .toString();
    final message = decoded['message']?.toString() ??
        (decoded.isEmpty && response.body.trim().isNotEmpty
            ? response.body.trim()
            : null);
    throw HubApiException(
      statusCode: response.statusCode,
      error: error,
      message: message,
    );
  }

  static ArtifactContent _decodeArtifactResponse(http.Response response) {
    if (response.statusCode < 200 || response.statusCode >= 300) {
      _decodeJsonResponse(response);
    }
    final contentType = response.headers['content-type'] ?? 'text/plain';
    final lower = contentType.toLowerCase();
    final isHtml = lower.contains('text/html');
    final isImage = lower.startsWith('image/');
    final filename = response.headers['x-detail-filename'];
    final detailVersion = response.headers['x-detail-version'];
    final stale = response.headers['x-detail-stale'] == '1';
    final snapshotAvailable =
        response.headers['x-detail-snapshot-available'] == '1';
    return ArtifactContent(
      content: isImage ? '' : response.body,
      isHtml: isHtml,
      contentType: contentType,
      bytes: isImage ? response.bodyBytes : null,
      filename: filename,
      detailVersion: detailVersion,
      stale: stale,
      snapshotAvailable: snapshotAvailable,
    );
  }
}
