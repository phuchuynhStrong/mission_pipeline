/// Typed, defensively parsed data models for the Mission Pipeline Cloud Fleet Hub API.
library;

String _asString(dynamic value, [String fallback = '']) {
  if (value is String) return value;
  if (value == null) return fallback;
  return value.toString();
}

String? _asNullableString(dynamic value) {
  if (value == null) return null;
  if (value is String) return value.isEmpty ? null : value;
  final s = value.toString();
  return s.isEmpty ? null : s;
}

int _asInt(dynamic value, [int fallback = 0]) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  if (value is String) return int.tryParse(value) ?? fallback;
  return fallback;
}

int? _asNullableInt(dynamic value) {
  if (value == null) return null;
  if (value is int) return value;
  if (value is num) return value.toInt();
  if (value is String) return int.tryParse(value);
  return null;
}

double _asDouble(dynamic value, [double fallback = 0.0]) {
  if (value is double) return value;
  if (value is num) return value.toDouble();
  if (value is String) return double.tryParse(value) ?? fallback;
  return fallback;
}

bool _asBool(dynamic value, [bool fallback = false]) {
  if (value is bool) return value;
  if (value is String) {
    final lower = value.toLowerCase();
    if (lower == 'true' || lower == '1') return true;
    if (lower == 'false' || lower == '0') return false;
  }
  if (value is num) return value != 0;
  return fallback;
}

Map<String, dynamic> _asMap(dynamic value) {
  if (value is Map<String, dynamic>) return value;
  if (value is Map) {
    return value.map((k, v) => MapEntry(k.toString(), v));
  }
  return const {};
}

List<dynamic> _asList(dynamic value) {
  if (value is List) return value;
  return const [];
}

List<String> _asStringList(dynamic value) {
  return _asList(value)
      .where((e) => e != null)
      .map((e) => e.toString())
      .where((e) => e.isNotEmpty)
      .toList(growable: false);
}

enum AuthMode { paired, direct }

class ConnectionConfig {
  const ConnectionConfig({
    required this.hubUrl,
    required this.token,
    this.deviceId,
    this.deviceName,
    this.authMode = AuthMode.paired,
  });

  final String hubUrl;
  final String token;
  final String? deviceId;
  final String? deviceName;
  final AuthMode authMode;

  String get normalizedHubUrl {
    final trimmed = hubUrl.trim();
    return trimmed.endsWith('/')
        ? trimmed.substring(0, trimmed.length - 1)
        : trimmed;
  }

  Map<String, dynamic> toJson() => {
    'hub_url': normalizedHubUrl,
    'token': token,
    'device_id': deviceId,
    'device_name': deviceName,
    'auth_mode': authMode.name,
  };

  factory ConnectionConfig.fromJson(Map<String, dynamic> json) {
    final modeRaw = _asString(json['auth_mode'], 'paired');
    return ConnectionConfig(
      hubUrl: _asString(json['hub_url']),
      token: _asString(json['token']),
      deviceId: _asNullableString(json['device_id']),
      deviceName: _asNullableString(json['device_name']),
      authMode: modeRaw == 'direct' ? AuthMode.direct : AuthMode.paired,
    );
  }
}

class PairExchangeResult {
  const PairExchangeResult({
    required this.deviceId,
    required this.deviceToken,
    this.apiVersion = 1,
  });

  final String deviceId;
  final String deviceToken;
  final int apiVersion;

  factory PairExchangeResult.fromJson(Map<String, dynamic> json) {
    return PairExchangeResult(
      deviceId: _asString(json['device_id']),
      deviceToken: _asString(json['device_token']),
      apiVersion: _asInt(json['api_version'], 1),
    );
  }
}

class ServerBuildInfo {
  const ServerBuildInfo({
    required this.version,
    this.commit,
  });

  final String version;
  final String? commit;

  String get displayLabel {
    final v = version.isNotEmpty
        ? (version.startsWith('v') ? version : 'v$version')
        : '';
    final c = commit?.trim() ?? '';
    if (v.isNotEmpty && c.isNotEmpty) return '$v · $c';
    if (v.isNotEmpty) return v;
    return c;
  }

  static ServerBuildInfo? tryParse(dynamic raw) {
    if (raw is! Map) return null;
    final m = _asMap(raw);
    final version = _asString(m['version']).trim();
    final commit = _asNullableString(m['commit'])?.trim();
    if (version.isEmpty && (commit == null || commit.isEmpty)) return null;
    return ServerBuildInfo(
      version: version,
      commit: (commit != null && commit.isNotEmpty) ? commit : null,
    );
  }
}

class BootstrapInfo {
  const BootstrapInfo({
    required this.apiVersion,
    required this.mode,
    required this.features,
    this.device,
    this.serverBuild,
  });

  final int apiVersion;
  final String mode;
  final Map<String, bool> features;
  final Map<String, dynamic>? device;
  final ServerBuildInfo? serverBuild;

  factory BootstrapInfo.fromJson(Map<String, dynamic> json) {
    final rawFeatures = _asMap(json['features']);
    final features = <String, bool>{};
    for (final entry in rawFeatures.entries) {
      features[entry.key] = _asBool(entry.value);
    }
    final dev = json['device'];
    return BootstrapInfo(
      apiVersion: _asInt(json['api_version'], 1),
      mode: _asString(json['mode'], 'hub'),
      features: features,
      device: dev is Map ? _asMap(dev) : null,
      serverBuild: ServerBuildInfo.tryParse(json['build']),
    );
  }
}

class AppReleaseInfo {
  const AppReleaseInfo({
    required this.version,
    required this.buildNumber,
    required this.downloadPath,
    this.filename,
    this.sizeBytes = 0,
    this.sha256,
    this.notes,
    this.uploadedAt,
  });

  final String version;
  final int buildNumber;
  final String downloadPath;
  final String? filename;
  final int sizeBytes;
  final String? sha256;
  final String? notes;
  final String? uploadedAt;

  String get displayVersion => 'v$version ($buildNumber)';

  factory AppReleaseInfo.fromJson(Map<String, dynamic> json) {
    return AppReleaseInfo(
      version: _asString(json['version']),
      buildNumber: _asInt(json['build_number'], 0),
      downloadPath: _asString(
        json['download_path'],
        '/api/mobile/release/download',
      ),
      filename: _asNullableString(json['filename']),
      sizeBytes: _asInt(json['size_bytes'], 0),
      sha256: _asNullableString(json['sha256']),
      notes: _asNullableString(json['notes']),
      uploadedAt: _asNullableString(json['uploaded_at']),
    );
  }
}

class RepoInfo {
  const RepoInfo({required this.name, required this.path});

  final String name;
  final String path;

  factory RepoInfo.fromJson(dynamic raw) {
    if (raw is String) {
      final segments = raw.split('/').where((s) => s.isNotEmpty).toList();
      return RepoInfo(name: segments.isEmpty ? raw : segments.last, path: raw);
    }
    final json = _asMap(raw);
    final name = _asString(json['name']);
    final path = _asString(json['path'], name);
    return RepoInfo(name: name.isEmpty ? path : name, path: path);
  }
}

class MachineInfo {
  const MachineInfo({
    required this.id,
    required this.name,
    this.hostname,
    this.platform,
    required this.status,
    this.statusHint = 'online',
    this.lastSeen,
    this.lastSeenAgeSec,
    this.maxMissions,
    this.activeMissions = 0,
    this.openEscalations = 0,
    this.repos = const [],
  });

  final String id;
  final String name;
  final String? hostname;
  final String? platform;
  final String status; // online | draining | offline
  final String statusHint;
  final String? lastSeen;
  final int? lastSeenAgeSec;
  final int? maxMissions;
  final int activeMissions;
  final int openEscalations;
  final List<RepoInfo> repos;

  bool get isOnline => status == 'online';
  bool get isDraining => status == 'draining';
  bool get isOffline => status == 'offline';

  factory MachineInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final id = _asString(json['id']);
    return MachineInfo(
      id: id,
      name: _asString(json['name'], id),
      hostname: _asNullableString(json['hostname']),
      platform: _asNullableString(json['platform']),
      status: _asString(json['status'], 'offline'),
      statusHint: _asString(json['status_hint'], 'online'),
      lastSeen: _asNullableString(json['last_seen']),
      lastSeenAgeSec: _asNullableInt(json['last_seen_age_sec']),
      maxMissions: _asNullableInt(json['max_missions']),
      activeMissions: _asInt(json['active_missions'], 0),
      openEscalations: _asInt(json['open_escalations'], 0),
      repos: _asList(json['repos']).map(RepoInfo.fromJson).toList(growable: false),
    );
  }
}

class StageStatusInfo {
  const StageStatusInfo({
    this.status,
    this.verdict,
    this.risk,
    this.gate,
    this.rounds,
  });

  final String? status;
  final String? verdict;
  final String? risk;
  final String? gate;
  final int? rounds;

  factory StageStatusInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return StageStatusInfo(
      status: _asNullableString(json['status']),
      verdict: _asNullableString(json['verdict']),
      risk: _asNullableString(json['risk']),
      gate: _asNullableString(json['gate']),
      rounds: _asNullableInt(json['rounds']),
    );
  }
}

class DroppedTicket {
  const DroppedTicket({
    required this.ticket,
    this.at,
    this.reason,
  });

  final String ticket;
  final String? at;
  final String? reason;

  factory DroppedTicket.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return DroppedTicket(
      ticket: _asString(json['ticket']),
      at: _asNullableString(json['at']),
      reason: _asNullableString(json['reason']),
    );
  }
}

class AwaitingCommandInfo {
  const AwaitingCommandInfo({
    required this.kind,
    required this.label,
    this.canMerge = false,
    this.reason,
  });

  final String kind; // 'merge' | 'pr_idle' | 'attention'
  final String label;
  final bool canMerge;
  final String? reason;

  bool get isMergeReady => kind == 'merge';

  static AwaitingCommandInfo? fromJson(dynamic raw) {
    if (raw == null || raw is! Map) return null;
    final json = _asMap(raw);
    final kind = _asString(json['kind']);
    if (kind.isEmpty) return null;
    final label = _asString(json['label']);
    return AwaitingCommandInfo(
      kind: kind,
      label: label.isNotEmpty
          ? label
          : (kind == 'merge'
              ? 'Ready to merge'
              : kind == 'pr_idle'
                  ? 'PR idle'
                  : 'Waiting for you'),
      canMerge: _asBool(json['can_merge']),
      reason: _asNullableString(json['reason']),
    );
  }
}

class MissionSummary {
  const MissionSummary({
    required this.repoSlug,
    required this.id,
    this.ticket,
    this.tickets = const [],
    this.droppedTickets = const [],
    this.title,
    this.stage,
    this.status,
    this.waiting = false,
    this.attention,
    this.note,
    this.updated,
    this.created,
    this.prNumber,
    this.prUrl,
    this.runId,
    this.stagesOrder = const [],
    this.stagesSummary = const {},
    this.terminal = false,
    this.greptile,
    this.epic,
    this.waitsFor = const [],
    this.merged = false,
    this.autopilot = false,
    this.machineId,
    this.machineName,
    this.machineStatus,
    this.awaitingCommand,
    this.hasAwaitingCommandField = false,
  });

  final String repoSlug;
  final String id;
  final String? ticket;
  final List<String> tickets;
  final List<DroppedTicket> droppedTickets;
  final String? title;
  final String? stage;
  final String? status;
  final bool waiting;
  final String? attention;
  final String? note;
  final String? updated;
  final String? created;
  final int? prNumber;
  final String? prUrl;
  final String? runId;
  final List<String> stagesOrder;
  final Map<String, StageStatusInfo> stagesSummary;
  final bool terminal;
  final String? greptile;
  final String? epic;
  final List<String> waitsFor;
  final bool merged;
  final bool autopilot;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;
  final AwaitingCommandInfo? awaitingCommand;
  final bool hasAwaitingCommandField;

  bool get isBundle => tickets.length > 1;

  String get ticketLabel {
    if (tickets.length > 1) return '${tickets.first}+${tickets.length - 1}';
    if (ticket != null && ticket!.isNotEmpty) return ticket!;
    return id;
  }

  String get displayTitle {
    if (title != null && title!.isNotEmpty) return title!;
    if (ticket != null && ticket!.isNotEmpty) return ticket!;
    return id;
  }

  factory MissionSummary.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final pr = _asMap(json['pr']);
    final rawStages = _asMap(json['stages_summary']);
    final stagesSummary = <String, StageStatusInfo>{};
    for (final entry in rawStages.entries) {
      stagesSummary[entry.key] = StageStatusInfo.fromJson(entry.value);
    }
    return MissionSummary(
      repoSlug: _asString(json['repo_slug']),
      id: _asString(json['id']),
      ticket: _asNullableString(json['ticket']),
      tickets: _asStringList(json['tickets']),
      droppedTickets: (json['dropped_tickets'] is List)
          ? (json['dropped_tickets'] as List)
              .map(DroppedTicket.fromJson)
              .where((d) => d.ticket.isNotEmpty)
              .toList(growable: false)
          : const [],
      title: _asNullableString(json['title']),
      stage: _asNullableString(json['stage']),
      status: _asNullableString(json['status']),
      waiting: _asBool(json['waiting']),
      attention: _asNullableString(json['attention']),
      note: _asNullableString(json['note']),
      updated: _asNullableString(json['updated']),
      created: _asNullableString(json['created']),
      prNumber: _asNullableInt(pr['number']),
      prUrl: _asNullableString(pr['url']),
      runId: _asNullableString(json['run_id']),
      stagesOrder: _asStringList(json['stages_order']),
      stagesSummary: stagesSummary,
      terminal: _asBool(json['terminal']),
      greptile: _asNullableString(json['greptile']),
      epic: _asNullableString(json['epic']),
      waitsFor: _asStringList(json['waits_for']),
      merged: _asBool(json['merged']),
      autopilot: _asBool(json['autopilot']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
      machineStatus: _asNullableString(json['machine_status']),
      awaitingCommand: AwaitingCommandInfo.fromJson(json['awaiting_command']),
      hasAwaitingCommandField: json.containsKey('awaiting_command'),
    );
  }
}

class EpicChild {
  const EpicChild({
    required this.id,
    this.ticket,
    this.title,
    this.stage,
    this.merged = false,
    this.waitsFor = const [],
    this.waiting = false,
    this.terminal = false,
  });

  final String id;
  final String? ticket;
  final String? title;
  final String? stage;
  final bool merged;
  final List<String> waitsFor;
  final bool waiting;
  final bool terminal;

  String get displayTitle {
    if (title != null && title!.isNotEmpty) return title!;
    if (ticket != null && ticket!.isNotEmpty) return ticket!;
    return id;
  }

  String get displayKey => (ticket != null && ticket!.isNotEmpty) ? ticket! : id;

  factory EpicChild.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return EpicChild(
      id: _asString(json['id']),
      ticket: _asNullableString(json['ticket']),
      title: _asNullableString(json['title']),
      stage: _asNullableString(json['stage']),
      merged: _asBool(json['merged']),
      waitsFor: _asStringList(json['waits_for']),
      waiting: _asBool(json['waiting']),
      terminal: _asBool(json['terminal']),
    );
  }
}

class EpicSummary {
  const EpicSummary({
    required this.repoSlug,
    required this.id,
    this.ticket,
    this.title,
    this.stage,
    this.status,
    this.updated,
    this.terminal = false,
    this.autopilot = false,
    this.machineId,
    this.machineName,
    this.machineStatus,
    this.missionsCount = 0,
    this.children = const [],
    this.merged = 0,
    this.waits = 0,
  });

  final String repoSlug;
  final String id;
  final String? ticket;
  final String? title;
  final String? stage;
  final String? status;
  final String? updated;
  final bool terminal;
  final bool autopilot;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;
  final int missionsCount;
  final List<EpicChild> children;
  final int merged;
  final int waits;

  String get displayTitle {
    if (title != null && title!.isNotEmpty) return title!;
    if (ticket != null && ticket!.isNotEmpty) return ticket!;
    return id;
  }

  int get totalChildren =>
      children.isNotEmpty ? children.length : missionsCount;

  double get progressRatio =>
      totalChildren > 0 ? (merged / totalChildren).clamp(0.0, 1.0) : 0.0;

  factory EpicSummary.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final rawChildren = _asList(json['children']);
    final children = rawChildren
        .whereType<Map>()
        .map(EpicChild.fromJson)
        .where((c) => c.id.isNotEmpty)
        .toList(growable: false);
    final missions = _asList(json['missions']);
    final count = children.isNotEmpty
        ? children.length
        : missions.isNotEmpty
            ? missions.length
            : _asInt(json['missions_count'], 0);
    final mergedCount = json['merged'] != null
        ? _asInt(json['merged'], 0)
        : children.where((c) => c.merged).length;
    final waitsCount = json['waits'] != null
        ? _asInt(json['waits'], 0)
        : children
            .where((c) => c.stage == 'queue' && c.waitsFor.isNotEmpty)
            .length;
    return EpicSummary(
      repoSlug: _asString(json['repo_slug']),
      id: _asString(json['id']),
      ticket: _asNullableString(json['ticket']),
      title: _asNullableString(json['title']),
      stage: _asNullableString(json['stage']),
      status: _asNullableString(json['status']),
      updated: _asNullableString(json['updated']),
      terminal: _asBool(json['terminal']),
      autopilot: _asBool(json['autopilot']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
      machineStatus: _asNullableString(json['machine_status']),
      missionsCount: count,
      children: children,
      merged: mergedCount,
      waits: waitsCount,
    );
  }
}

class EpicWaitEdge {
  const EpicWaitEdge({
    required this.from,
    required this.to,
    this.why = '',
  });

  final String from;
  final String to;
  final String why;

  factory EpicWaitEdge.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return EpicWaitEdge(
      from: _asString(json['from']),
      to: _asString(json['to']),
      why: _asString(json['why']),
    );
  }
}

class EpicOrder {
  const EpicOrder({
    this.ready = false,
    this.waits = const [],
  });

  final bool ready;
  final List<EpicWaitEdge> waits;

  factory EpicOrder.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return EpicOrder(
      ready: _asBool(json['ready']),
      waits: _asList(json['waits'])
          .map(EpicWaitEdge.fromJson)
          .where((w) => w.from.isNotEmpty && w.to.isNotEmpty)
          .toList(growable: false),
    );
  }
}

class EpicDetail {
  const EpicDetail({
    required this.epic,
    this.events = const [],
    this.order = const EpicOrder(),
    this.waves = const {},
    this.artifacts = const [],
    this.machineId,
    this.machineName,
    this.machineStatus,
  });

  final EpicSummary epic;
  final List<MissionEvent> events;
  final EpicOrder order;
  final Map<String, int> waves;
  final List<ArtifactRef> artifacts;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;

  factory EpicDetail.fromJson(Map<String, dynamic> json) {
    final rawArtifacts = _asList(json['artifacts']);
    final artifacts = <ArtifactRef>[];
    for (var i = 0; i < rawArtifacts.length; i++) {
      artifacts.add(ArtifactRef.fromJson(rawArtifacts[i], index: i));
    }
    final rawWaves = _asMap(json['waves']);
    final waves = <String, int>{};
    for (final entry in rawWaves.entries) {
      waves[entry.key] = _asInt(entry.value, 1);
    }
    final epic = EpicSummary.fromJson(json['epic']);
    return EpicDetail(
      epic: epic,
      events: _asList(json['events'])
          .map(MissionEvent.fromJson)
          .toList(growable: false),
      order: EpicOrder.fromJson(json['order']),
      waves: waves,
      artifacts: artifacts,
      machineId: _asNullableString(json['machine_id']) ?? epic.machineId,
      machineName: _asNullableString(json['machine_name']) ?? epic.machineName,
      machineStatus:
          _asNullableString(json['machine_status']) ?? epic.machineStatus,
    );
  }
}

class DetailSnapshotInfo {
  const DetailSnapshotInfo({
    required this.sha256,
    this.size = 0,
    this.file,
    this.capturedAt,
  });

  final String sha256;
  final int size;
  final String? file;
  final String? capturedAt;

  static DetailSnapshotInfo? tryParse(dynamic raw) {
    if (raw is! Map) return null;
    final m = _asMap(raw);
    final sha = _asString(m['sha256']).trim();
    final file = _asNullableString(m['file']);
    if (sha.isEmpty && (file == null || file.isEmpty)) return null;
    return DetailSnapshotInfo(
      sha256: sha,
      size: _asInt(m['size'], 0),
      file: file,
      capturedAt: _asNullableString(m['captured_at']),
    );
  }
}

/// Inline draft or persisted annotation (line-anchored or image pin).
class DraftAnnotation {
  const DraftAnnotation({
    this.id = '',
    required this.kind, // 'line' | 'image_pin'
    this.file,
    this.lineStart,
    this.lineEnd,
    this.quote,
    this.xPct,
    this.yPct,
    this.pin,
    required this.comment,
    this.version,
  });

  final String id;
  final String kind;
  final String? file;
  final int? lineStart;
  final int? lineEnd;
  final String? quote;
  final double? xPct;
  final double? yPct;
  final int? pin;
  final String comment;
  final String? version; // 'sent' | 'current'

  bool get isImagePin => kind == 'image_pin';
  bool get isLine => kind != 'image_pin';

  String get locationLabel {
    final baseFile = file != null && file!.isNotEmpty
        ? file!.split('/').last
        : null;
    if (isImagePin) {
      final pinLabel = pin != null ? 'Pin #$pin' : 'Pin';
      final coords = (xPct != null && yPct != null)
          ? ' (${xPct!.toStringAsFixed(1)}%, ${yPct!.toStringAsFixed(1)}%)'
          : '';
      return baseFile != null ? '$baseFile · $pinLabel$coords' : '$pinLabel$coords';
    }
    String lines = '';
    if (lineStart != null) {
      lines = (lineEnd != null && lineEnd != lineStart)
          ? 'L$lineStart–L$lineEnd'
          : 'L$lineStart';
    }
    if (baseFile != null && lines.isNotEmpty) return '$baseFile:$lines';
    if (lines.isNotEmpty) return lines;
    return baseFile ?? 'Note';
  }

  Map<String, dynamic> toJson() {
    if (isImagePin) {
      return {
        'kind': 'image_pin',
        if (file != null && file!.isNotEmpty) 'file': file,
        if (xPct != null) 'x_pct': double.parse(xPct!.toStringAsFixed(1)),
        if (yPct != null) 'y_pct': double.parse(yPct!.toStringAsFixed(1)),
        if (pin != null) 'pin': pin,
        'comment': comment,
        if (version != null && version!.isNotEmpty) 'version': version,
      };
    }
    return {
      'kind': 'line',
      if (file != null && file!.isNotEmpty) 'file': file,
      if (lineStart != null) 'line_start': lineStart,
      if (lineEnd != null) 'line_end': lineEnd,
      if (quote != null && quote!.isNotEmpty) 'quote': quote,
      'comment': comment,
      if (version != null && version!.isNotEmpty) 'version': version,
    };
  }

  static DraftAnnotation? tryParse(dynamic raw) {
    if (raw is! Map) return null;
    final m = _asMap(raw);
    final comment = _asString(m['comment']).trim();
    if (comment.isEmpty) return null;
    final kind = _asString(m['kind'], 'line') == 'image_pin'
        ? 'image_pin'
        : 'line';
    return DraftAnnotation(
      id: _asString(m['id']),
      kind: kind,
      file: _asNullableString(m['file']),
      lineStart: _asNullableInt(m['line_start']),
      lineEnd: _asNullableInt(m['line_end']),
      quote: _asNullableString(m['quote']),
      xPct: m['x_pct'] != null ? _asDouble(m['x_pct']) : null,
      yPct: m['y_pct'] != null ? _asDouble(m['y_pct']) : null,
      pin: _asNullableInt(m['pin']),
      comment: comment,
      version: _asNullableString(m['version']),
    );
  }
}

List<DraftAnnotation> _parseAnnotations(dynamic raw) {
  return _asList(raw)
      .map(DraftAnnotation.tryParse)
      .whereType<DraftAnnotation>()
      .toList(growable: false);
}

class ChecklistItem {
  const ChecklistItem({
    required this.lineIndex,
    required this.checked,
    required this.text,
    this.indent = 0,
  });

  final int lineIndex;
  final bool checked;
  final String text;
  final int indent;

  factory ChecklistItem.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return ChecklistItem(
      lineIndex: _asInt(json['line_index'], 0),
      checked: _asBool(json['checked']),
      text: _asString(json['text']),
      indent: _asInt(json['indent'], 0),
    );
  }
}

class ChecklistSummary {
  const ChecklistSummary({
    required this.done,
    required this.total,
    this.items = const [],
  });

  final int done;
  final int total;
  final List<ChecklistItem> items;

  bool get isComplete => total > 0 && done >= total;
  double get progress => total > 0 ? (done / total).clamp(0.0, 1.0) : 0.0;

  static ChecklistSummary? tryParse(dynamic raw) {
    if (raw is! Map) return null;
    final json = _asMap(raw);
    final total = _asInt(json['total'], 0);
    final done = _asInt(json['done'], 0);
    final items = _asList(json['items'])
        .map(ChecklistItem.fromJson)
        .toList(growable: false);
    if (total <= 0 && items.isEmpty) return null;
    return ChecklistSummary(
      done: done,
      total: total > 0 ? total : items.length,
      items: items,
    );
  }
}

class ItemDetailMeta {
  const ItemDetailMeta({
    this.detailPath,
    required this.filename,
    required this.kind,
    required this.contentType,
    this.editable = false,
    this.checklist,
    this.stale = false,
    this.snapshotAvailable = false,
    this.liveExists = true,
    this.sentSha256,
    this.currentSha256,
    this.capturedAt,
    this.version = 'current',
  });

  final String? detailPath;
  final String filename;
  final String kind; // html | image | guided_review | diff | markdown | json | text
  final String contentType;
  final bool editable;
  final ChecklistSummary? checklist;
  final bool stale;
  final bool snapshotAvailable;
  final bool liveExists;
  final String? sentSha256;
  final String? currentSha256;
  final String? capturedAt;
  final String version; // current | sent

  bool get isImage => kind == 'image' || contentType.toLowerCase().startsWith('image/');
  bool get isHtml => kind == 'html' || contentType.toLowerCase().contains('text/html');
  bool get isGuidedReview => kind == 'guided_review';
  bool get isDiff => kind == 'diff';

  factory ItemDetailMeta.fromJson(Map<String, dynamic> json) {
    return ItemDetailMeta(
      detailPath: _asNullableString(json['detail_path']),
      filename: _asString(json['filename'], 'artifact'),
      kind: _asString(json['kind'], 'text'),
      contentType: _asString(json['content_type'], 'text/plain'),
      editable: _asBool(json['editable']),
      checklist: ChecklistSummary.tryParse(json['checklist']),
      stale: _asBool(json['stale']),
      snapshotAvailable: _asBool(json['snapshot_available']),
      liveExists: _asBool(json['live_exists'], true),
      sentSha256: _asNullableString(json['sent_sha256']),
      currentSha256: _asNullableString(json['current_sha256']),
      capturedAt: _asNullableString(json['captured_at']),
      version: _asString(json['version'], 'current') == 'sent'
          ? 'sent'
          : 'current',
    );
  }
}

class DiffHunk {
  const DiffHunk({
    required this.header,
    this.lines = const [],
  });

  final String header;
  final List<String> lines;

  /// Starting line number in the new file parsed from `@@ -a,b +c,d @@`.
  int get newStartLine {
    final match = RegExp(r'\+(\d+)').firstMatch(header);
    if (match == null) return 1;
    return int.tryParse(match.group(1)!) ?? 1;
  }

  factory DiffHunk.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final rawLines = _asList(json['lines'])
        .where((e) => e != null)
        .map((e) => e.toString())
        .toList(growable: false);
    return DiffHunk(
      header: _asString(json['header']),
      lines: rawLines,
    );
  }
}

class GuidedReviewFile {
  const GuidedReviewFile({
    required this.path,
    this.note,
    this.inDiff = false,
    this.status,
    this.hunksData = const [],
  });

  final String path;
  final String? note;
  final bool inDiff;
  final String? status; // added | modified | deleted | renamed | null
  final List<DiffHunk> hunksData;

  factory GuidedReviewFile.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return GuidedReviewFile(
      path: _asString(json['path']),
      note: _asNullableString(json['note']),
      inDiff: _asBool(json['in_diff']),
      status: _asNullableString(json['status']),
      hunksData: _asList(json['hunks_data'])
          .map(DiffHunk.fromJson)
          .toList(growable: false),
    );
  }
}

class GuidedReviewSection {
  const GuidedReviewSection({
    required this.id,
    required this.title,
    this.summary = '',
    this.files = const [],
  });

  final String id;
  final String title;
  final String summary;
  final List<GuidedReviewFile> files;

  factory GuidedReviewSection.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return GuidedReviewSection(
      id: _asString(json['id']),
      title: _asString(json['title']),
      summary: _asString(json['summary']),
      files: _asList(json['files'])
          .map(GuidedReviewFile.fromJson)
          .where((f) => f.path.isNotEmpty)
          .toList(growable: false),
    );
  }
}

class UncoveredDiffFile {
  const UncoveredDiffFile({
    required this.path,
    this.status,
    this.hunks = const [],
  });

  final String path;
  final String? status;
  final List<DiffHunk> hunks;

  factory UncoveredDiffFile.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return UncoveredDiffFile(
      path: _asString(json['path']),
      status: _asNullableString(json['status']),
      hunks: _asList(json['hunks'])
          .map(DiffHunk.fromJson)
          .toList(growable: false),
    );
  }
}

class GuidedReviewCoverage {
  const GuidedReviewCoverage({
    this.totalDiffFiles = 0,
    this.coveredFiles = const [],
    this.uncoveredFiles = const [],
    this.unknownFiles = const [],
    this.verified = false,
    this.sections = const [],
    this.uncoveredDiffs = const [],
  });

  final int totalDiffFiles;
  final List<String> coveredFiles;
  final List<String> uncoveredFiles;
  final List<String> unknownFiles;
  final bool verified;
  final List<GuidedReviewSection> sections;
  final List<UncoveredDiffFile> uncoveredDiffs;

  factory GuidedReviewCoverage.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return GuidedReviewCoverage(
      totalDiffFiles: _asInt(json['total_diff_files'], 0),
      coveredFiles: _asStringList(json['covered_files']),
      uncoveredFiles: _asStringList(json['uncovered_files']),
      unknownFiles: _asStringList(json['unknown_files']),
      verified: _asBool(json['verified']),
      sections: _asList(json['sections'])
          .map(GuidedReviewSection.fromJson)
          .toList(growable: false),
      uncoveredDiffs: _asList(json['uncovered_diffs'])
          .map(UncoveredDiffFile.fromJson)
          .where((f) => f.path.isNotEmpty)
          .toList(growable: false),
    );
  }
}

class GuidedReviewResponse {
  const GuidedReviewResponse({
    this.title,
    this.summary,
    this.diffPath,
    this.diffFound = false,
    this.version = 'current',
    required this.coverage,
  });

  final String? title;
  final String? summary;
  final String? diffPath;
  final bool diffFound;
  final String version;
  final GuidedReviewCoverage coverage;

  factory GuidedReviewResponse.fromJson(Map<String, dynamic> json) {
    final review = _asMap(json['review']);
    return GuidedReviewResponse(
      title: _asNullableString(review['title']),
      summary: _asNullableString(review['summary']),
      diffPath: _asNullableString(json['diff_path']) ??
          _asNullableString(review['diff_path']),
      diffFound: _asBool(json['diff_found']),
      version: _asString(json['version'], 'current'),
      coverage: GuidedReviewCoverage.fromJson(json['coverage']),
    );
  }
}

class DiscussionMessage {
  const DiscussionMessage({
    required this.id,
    required this.text,
    this.at,
    this.from,
    this.mode,
    this.status,
    this.error,
    this.annotations = const [],
  });

  final String id;
  final String text;
  final String? at;
  final String? from; // 'user' | 'agent' | ...
  final String? mode; // 'ask' | 'instruct'
  final String? status; // 'sending' | 'sent' | 'failed'
  final String? error;
  final List<DraftAnnotation> annotations;

  bool get isUser => (from ?? '').toLowerCase() == 'user';
  bool get isAgent => (from ?? '').toLowerCase() == 'agent';

  factory DiscussionMessage.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return DiscussionMessage(
      id: _asString(json['id']),
      text: _asString(json['text']),
      at: _asNullableString(json['at']),
      from: _asNullableString(json['role']) ?? _asNullableString(json['from']),
      mode: _asNullableString(json['mode']),
      status: _asNullableString(json['status']),
      error: _asNullableString(json['error']),
      annotations: _parseAnnotations(json['annotations']),
    );
  }
}

class EscalationOption {
  const EscalationOption({
    required this.label,
    this.imagePath,
    this.caption,
  });

  final String label;
  final String? imagePath;
  final String? caption;

  bool get hasImage => imagePath != null && imagePath!.isNotEmpty;

  static EscalationOption? tryParse(dynamic raw) {
    if (raw is String) {
      final s = raw.trim();
      return s.isEmpty ? null : EscalationOption(label: s);
    }
    if (raw is Map) {
      final m = _asMap(raw);
      final label = _asString(m['label']).trim();
      if (label.isEmpty) return null;
      return EscalationOption(
        label: label,
        imagePath: _asNullableString(m['image_path']),
        caption: _asNullableString(m['caption']),
      );
    }
    return null;
  }
}

List<EscalationOption> _parseEscalationOptions(dynamic raw) {
  return _asList(raw)
      .map(EscalationOption.tryParse)
      .whereType<EscalationOption>()
      .toList(growable: false);
}

/// One open choice of a spec on an "Early choices" card. The build goes on
/// with [marked]; the owner can pick one of [others].
class EscalationChoice {
  const EscalationChoice({
    required this.id,
    required this.topic,
    required this.marked,
    this.others = const [],
    this.why = '',
  });

  final String id;
  final String topic;
  final String marked;
  final List<String> others;
  final String why;

  List<String> get answers => [marked, ...others];

  static EscalationChoice? tryParse(dynamic raw) {
    final json = _asMap(raw);
    final id = _asString(json['id']);
    final marked = _asString(json['marked']);
    if (id.isEmpty || marked.isEmpty) return null;
    return EscalationChoice(
      id: id,
      topic: _asString(json['topic']),
      marked: marked,
      others: _asList(
        json['others'],
      ).whereType<String>().toList(growable: false),
      why: _asString(json['why']),
    );
  }
}

/// The answer text of an "Early choices" card: one line "A3: answer" for each
/// choice that differs from the marked one, then the owner's [ownWords].
/// scripts/flow_rules.py compare_answer reads the same lines.
String earlyChoicesAnswer(
  List<EscalationChoice> choices,
  Map<String, String> picked, {
  String ownWords = '',
}) {
  final lines = [
    for (final c in choices)
      if (picked[c.id] != null && picked[c.id] != c.marked)
        '${c.id}: ${picked[c.id]}',
    if (ownWords.trim().isNotEmpty) ownWords.trim(),
  ];
  return lines.isEmpty ? 'Keep the marked answers' : lines.join('\n');
}

class EscalationItem {
  const EscalationItem({
    required this.id,
    this.created,
    this.updated,
    required this.station,
    this.missionSlug,
    this.missionId,
    this.missionTicket,
    this.missionTitle,
    this.title,
    required this.question,
    this.options = const [],
    this.structuredOptions = const [],
    this.choices = const [],
    this.recommendation,
    this.detailPath,
    this.detailSnapshot,
    required this.status,
    this.triageStatus = 'active',
    this.pinned = false,
    this.checklist,
    this.answerText,
    this.answerAt,
    this.answerAnnotations = const [],
    this.closedReason,
    this.discussion = const [],
    this.discussing = false,
    this.machineId,
    this.machineName,
    this.machineStatus,
  });

  final String id;
  final String? created;
  final String? updated;
  final String station;
  final String? missionSlug;
  final String? missionId;
  final String? missionTicket;
  final String? missionTitle;
  final String? title;
  final String question;
  final List<String> options;
  final List<EscalationOption> structuredOptions;
  final List<EscalationChoice> choices;
  final String? recommendation;
  final String? detailPath;
  final DetailSnapshotInfo? detailSnapshot;
  final String status; // open | sending | answered | delivery_failed | closed
  final String triageStatus; // active | on_hold
  final bool pinned;
  final ChecklistSummary? checklist;
  final String? answerText;
  final String? answerAt;
  final List<DraftAnnotation> answerAnnotations;
  final String? closedReason;
  final List<DiscussionMessage> discussion;
  final bool discussing;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;

  bool get isMissionless => missionId == null || missionId!.isEmpty;
  bool get isClaimable => status == 'open' || status == 'delivery_failed';
  bool get isOnHold => triageStatus == 'on_hold';
  bool get hasChecklist => checklist != null && checklist!.total > 0;
  bool get hasDetail => detailPath != null && detailPath!.isNotEmpty;
  bool get hasSnapshot => detailSnapshot != null;
  bool get hasVisualOptions => structuredOptions.any((o) => o.hasImage);

  factory EscalationItem.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final mission = _asMap(json['mission']);
    final answer = _asMap(json['answer']);
    final parsedOpts = _parseEscalationOptions(json['options']);
    final rawThread = json['thread'] is List
        ? json['thread']
        : json['discussion'];
    return EscalationItem(
      id: _asString(json['id']),
      created: _asNullableString(json['created']),
      updated: _asNullableString(json['updated']),
      station: _asString(json['station'], 'escalation'),
      missionSlug: _asNullableString(mission['repo_slug']),
      missionId: _asNullableString(mission['id']),
      missionTicket: _asNullableString(mission['ticket']),
      missionTitle: _asNullableString(mission['title']),
      title: _asNullableString(json['title']),
      question: _asString(json['question']),
      options: parsedOpts.map((o) => o.label).toList(growable: false),
      structuredOptions: parsedOpts,
      choices: _asList(json['choices'])
          .map(EscalationChoice.tryParse)
          .whereType<EscalationChoice>()
          .toList(growable: false),
      recommendation: _asNullableString(json['recommendation']),
      detailPath: _asNullableString(json['detail_path']),
      detailSnapshot: DetailSnapshotInfo.tryParse(json['detail_snapshot']),
      status: _asString(json['status'], 'open'),
      triageStatus: _asString(json['triage_status'], 'active') == 'on_hold'
          ? 'on_hold'
          : 'active',
      pinned: _asBool(json['pinned']),
      checklist: ChecklistSummary.tryParse(json['checklist']),
      answerText: _asNullableString(answer['text']),
      answerAt: _asNullableString(answer['at']),
      answerAnnotations: _parseAnnotations(answer['annotations']),
      closedReason: _asNullableString(json['closed_reason']),
      discussion: _asList(rawThread)
          .map(DiscussionMessage.fromJson)
          .toList(growable: false),
      discussing: _asBool(json['discussing']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
      machineStatus: _asNullableString(json['machine_status']),
    );
  }
}

class QueuedMission {
  const QueuedMission({
    required this.id,
    this.ticket = '',
    this.prompt = '',
    required this.repo,
    this.baseBranch = '',
    this.autopilot = false,
    this.mode = 'normal',
    this.priority = 0,
    required this.status,
    this.assignedMachineId,
    this.error,
    this.createdAt,
    this.updatedAt,
  });

  final String id;
  final String ticket;
  final String prompt;
  final String repo;
  final String baseBranch;
  final bool autopilot;
  final String mode;
  final int priority;
  final String status; // queued | dispatching | dispatched | cancelled | failed
  final String? assignedMachineId;
  final String? error;
  final String? createdAt;
  final String? updatedAt;

  String get displayLabel {
    if (ticket.isNotEmpty) return ticket;
    if (prompt.isNotEmpty) {
      return prompt.length > 60 ? '${prompt.substring(0, 60)}...' : prompt;
    }
    return id;
  }

  factory QueuedMission.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return QueuedMission(
      id: _asString(json['id']),
      ticket: _asString(json['ticket']),
      prompt: _asString(json['prompt']),
      repo: _asString(json['repo']),
      baseBranch: _asString(json['base_branch']),
      autopilot: _asBool(json['autopilot']),
      mode: _asString(json['mode'], 'normal'),
      priority: _asInt(json['priority'], 0),
      status: _asString(json['status'], 'queued'),
      assignedMachineId: _asNullableString(json['assigned_machine_id']),
      error: _asNullableString(json['error']),
      createdAt: _asNullableString(json['created_at']),
      updatedAt: _asNullableString(json['updated_at']),
    );
  }
}

class SchedulerConfig {
  const SchedulerConfig({
    this.enabled = false,
    this.policy = 'least_loaded',
    this.defaultMaxMissions = 3,
    this.preferredMachineId,
  });

  final bool enabled;
  final String policy; // least_loaded | round_robin | prefer_machine
  final int defaultMaxMissions;
  final String? preferredMachineId;

  static const List<String> policies = [
    'least_loaded',
    'round_robin',
    'prefer_machine',
  ];

  SchedulerConfig copyWith({
    bool? enabled,
    String? policy,
    int? defaultMaxMissions,
    String? preferredMachineId,
  }) {
    return SchedulerConfig(
      enabled: enabled ?? this.enabled,
      policy: policy ?? this.policy,
      defaultMaxMissions: defaultMaxMissions ?? this.defaultMaxMissions,
      preferredMachineId: preferredMachineId ?? this.preferredMachineId,
    );
  }

  factory SchedulerConfig.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final policy = _asString(json['policy'], 'least_loaded');
    return SchedulerConfig(
      enabled: _asBool(json['enabled']),
      policy: policies.contains(policy) ? policy : 'least_loaded',
      defaultMaxMissions: _asInt(json['default_max_missions'], 3),
      preferredMachineId: _asNullableString(json['preferred_machine_id']),
    );
  }
}

class NoticeInfo {
  const NoticeInfo({
    required this.id,
    this.kind,
    this.text = '',
    this.at,
    this.ticket,
    this.missionId,
    this.repoSlug,
    this.machineId,
    this.machineName,
  });

  final String id;
  final String? kind;
  final String text;
  final String? at;
  final String? ticket;
  final String? missionId;
  final String? repoSlug;
  final String? machineId;
  final String? machineName;

  factory NoticeInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final mission = _asMap(json['mission']);
    return NoticeInfo(
      id: _asString(json['id']),
      kind: _asNullableString(json['kind']),
      text: _asString(json['text'] ?? json['message']),
      at: _asNullableString(json['at']),
      ticket: _asNullableString(json['ticket']) ??
          _asNullableString(mission['ticket']),
      missionId: _asNullableString(json['mission_id']) ??
          _asNullableString(mission['id']),
      repoSlug: _asNullableString(json['repo_slug']) ??
          _asNullableString(mission['repo_slug']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
    );
  }
}

class WorkerInfo {
  const WorkerInfo({
    this.runId,
    this.dispatchId,
    this.state,
    this.liveness,
    this.agent,
    this.missionId,
    this.machineId,
    this.machineName,
  });

  final String? runId;
  final String? dispatchId;
  final String? state;
  final String? liveness;
  final String? agent;
  final String? missionId;
  final String? machineId;
  final String? machineName;

  bool get isLive {
    if (liveness == 'live' || liveness == 'alive') return true;
    if (liveness == 'exited' || liveness == 'dead') return false;
    return state == 'running' || state == 'waiting';
  }

  factory WorkerInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return WorkerInfo(
      runId: _asNullableString(json['run_id']),
      dispatchId: _asNullableString(json['dispatch_id']),
      state: _asNullableString(json['state']),
      liveness: _asNullableString(json['liveness']),
      agent: _asNullableString(json['agent']),
      missionId: _asNullableString(json['mission_id']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
    );
  }
}

class CoordinatorInfo {
  const CoordinatorInfo({
    this.status = 'unknown',
    this.heartbeatAt,
    this.heartbeatAgeSec,
    this.watchdogPaused = false,
    this.watchdogFailures = 0,
    this.activeWorkers = 0,
    this.onlineMachines = 0,
    this.totalMachines = 0,
  });

  final String status;
  final String? heartbeatAt;
  final int? heartbeatAgeSec;
  final bool watchdogPaused;
  final int watchdogFailures;
  final int activeWorkers;
  final int onlineMachines;
  final int totalMachines;

  factory CoordinatorInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return CoordinatorInfo(
      status: _asString(json['status'], 'unknown'),
      heartbeatAt: _asNullableString(json['heartbeat_at']),
      heartbeatAgeSec: _asNullableInt(json['heartbeat_age_sec']),
      watchdogPaused: _asBool(json['watchdog_paused']),
      watchdogFailures: _asInt(json['watchdog_failures'], 0),
      activeWorkers: _asInt(json['active_workers'], 0),
      onlineMachines: _asInt(json['online_machines'], 0),
      totalMachines: _asInt(json['total_machines'], 0),
    );
  }
}

class CoordinatorChatMessage {
  const CoordinatorChatMessage({
    required this.id,
    required this.role,
    required this.text,
    this.at,
    this.status,
    this.error,
    this.machineId,
    this.machineName,
  });

  final String id;
  final String role; // user | agent
  final String text;
  final String? at;
  final String? status; // sending | sent | failed
  final String? error;
  final String? machineId;
  final String? machineName;

  bool get isUser => role == 'user';
  bool get isFailed => status == 'failed';

  factory CoordinatorChatMessage.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return CoordinatorChatMessage(
      id: _asString(json['id']),
      role: _asString(json['role'], 'agent'),
      text: _asString(json['text']),
      at: _asNullableString(json['at']),
      status: _asNullableString(json['status']),
      error: _asNullableString(json['error']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
    );
  }
}

class CoordinatorChatState {
  const CoordinatorChatState({
    this.updated,
    this.discussing = false,
    this.thread = const [],
  });

  final String? updated;
  final bool discussing;
  final List<CoordinatorChatMessage> thread;

  factory CoordinatorChatState.fromJson(dynamic raw) {
    if (raw == null) return const CoordinatorChatState();
    final json = _asMap(raw);
    return CoordinatorChatState(
      updated: _asNullableString(json['updated']),
      discussing: _asBool(json['discussing']),
      thread: _asList(json['thread'])
          .map(CoordinatorChatMessage.fromJson)
          .toList(growable: false),
    );
  }
}

class FleetState {
  const FleetState({
    this.mode = 'hub',
    this.generated,
    this.machines = const [],
    this.missions = const [],
    this.epics = const [],
    this.items = const [],
    this.notices = const [],
    this.workers = const [],
    this.queue = const [],
    this.scheduler = const SchedulerConfig(),
    this.coordinator = const CoordinatorInfo(),
    this.coordinatorChat = const CoordinatorChatState(),
    this.serverBuild,
  });

  final String mode;
  final String? generated;
  final List<MachineInfo> machines;
  final List<MissionSummary> missions;
  final List<EpicSummary> epics;
  final List<EscalationItem> items;
  final List<NoticeInfo> notices;
  final List<WorkerInfo> workers;
  final List<QueuedMission> queue;
  final SchedulerConfig scheduler;
  final CoordinatorInfo coordinator;
  final CoordinatorChatState coordinatorChat;
  final ServerBuildInfo? serverBuild;

  int get openEscalationCount => items.where((i) => i.isClaimable).length;
  int get activeMissionCount => missions.where((m) => !m.terminal).length;

  factory FleetState.fromJson(Map<String, dynamic> json) {
    return FleetState(
      mode: _asString(json['mode'], 'hub'),
      generated: _asNullableString(json['generated']),
      machines: _asList(json['machines'])
          .map(MachineInfo.fromJson)
          .toList(growable: false),
      missions: _asList(json['missions'])
          .map(MissionSummary.fromJson)
          .toList(growable: false),
      epics: _asList(json['epics'])
          .map(EpicSummary.fromJson)
          .toList(growable: false),
      items: _asList(json['items'])
          .map(EscalationItem.fromJson)
          .toList(growable: false),
      notices: _asList(json['notices'])
          .map(NoticeInfo.fromJson)
          .toList(growable: false),
      workers: _asList(json['workers'])
          .map(WorkerInfo.fromJson)
          .toList(growable: false),
      queue: _asList(json['queue'])
          .map(QueuedMission.fromJson)
          .toList(growable: false),
      scheduler: SchedulerConfig.fromJson(json['scheduler']),
      coordinator: CoordinatorInfo.fromJson(json['coordinator']),
      coordinatorChat: CoordinatorChatState.fromJson(json['coordinator_chat']),
      serverBuild: ServerBuildInfo.tryParse(json['build']),
    );
  }
}

class ArtifactRef {
  const ArtifactRef({
    required this.index,
    required this.label,
    required this.kind,
    required this.value,
    this.previewable = false,
    this.format,
  });

  final int index;
  final String label;
  final String kind; // path | url
  final String value;
  final bool previewable;
  final String? format; // html | text | null

  bool get isHtml =>
      format == 'html' || value.toLowerCase().endsWith('.html') || value.toLowerCase().endsWith('.htm');

  factory ArtifactRef.fromJson(dynamic raw, {int index = 0}) {
    final json = _asMap(raw);
    return ArtifactRef(
      index: index,
      label: _asString(json['label'], 'Artifact #$index'),
      kind: _asString(json['kind'], 'path'),
      value: _asString(json['value']),
      previewable: _asBool(json['previewable']),
      format: _asNullableString(json['format']),
    );
  }
}

class LaneBar {
  const LaneBar({
    required this.role,
    required this.slot,
    required this.name,
    this.dispatch,
    this.start,
    this.end,
    required this.y1,
    required this.y2,
    this.open = false,
    this.outcome,
    this.duration = '',
  });

  final String role;
  final int slot;
  final String name;
  final String? dispatch;
  final String? start;
  final String? end;
  final double y1;
  final double y2;
  final bool open;
  final String? outcome;
  final String duration;

  factory LaneBar.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return LaneBar(
      role: _asString(json['role'], 'worker'),
      slot: _asInt(json['slot'], 0),
      name: _asString(json['name']),
      dispatch: _asNullableString(json['dispatch']),
      start: _asNullableString(json['start']),
      end: _asNullableString(json['end']),
      y1: _asDouble(json['y1'], 0),
      y2: _asDouble(json['y2'], 6),
      open: _asBool(json['open']),
      outcome: _asNullableString(json['outcome']),
      duration: _asString(json['duration']),
    );
  }
}

class TimelineColumn {
  const TimelineColumn({required this.role, this.slots = 1});

  final String role;
  final int slots;

  factory TimelineColumn.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return TimelineColumn(
      role: _asString(json['role'], 'worker'),
      slots: _asInt(json['slots'], 1).clamp(1, 16),
    );
  }
}

class TimelineBand {
  const TimelineBand({
    required this.kind,
    required this.y1,
    required this.y2,
    required this.label,
  });

  final String kind; // wait | idle | skip
  final double y1;
  final double y2;
  final String label;

  factory TimelineBand.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return TimelineBand(
      kind: _asString(json['kind'], 'idle'),
      y1: _asDouble(json['y1'], 0),
      y2: _asDouble(json['y2'], 36),
      label: _asString(json['label']),
    );
  }
}

class TimelineTick {
  const TimelineTick({required this.y, required this.label});

  final double y;
  final String label;

  factory TimelineTick.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return TimelineTick(
      y: _asDouble(json['y'], 0),
      label: _asString(json['label']),
    );
  }
}

class TimelineLayout {
  const TimelineLayout({
    this.height = 0,
    this.columns = const [],
    this.bars = const [],
    this.bands = const [],
    this.ticks = const [],
  });

  final double height;
  final List<TimelineColumn> columns;
  final List<LaneBar> bars;
  final List<TimelineBand> bands;
  final List<TimelineTick> ticks;

  bool get isEmpty => bars.isEmpty || columns.isEmpty;

  factory TimelineLayout.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return TimelineLayout(
      height: _asDouble(json['height'], 0),
      columns: _asList(json['columns'])
          .map(TimelineColumn.fromJson)
          .toList(growable: false),
      bars: _asList(json['bars']).map(LaneBar.fromJson).toList(growable: false),
      bands: _asList(json['bands'])
          .map(TimelineBand.fromJson)
          .toList(growable: false),
      ticks: _asList(json['ticks'])
          .map(TimelineTick.fromJson)
          .toList(growable: false),
    );
  }
}

class MissionEvent {
  const MissionEvent({this.at, required this.text, this.isLane = false});

  final String? at;
  final String text;
  final bool isLane;

  factory MissionEvent.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return MissionEvent(
      at: _asNullableString(json['at']),
      text: _asString(json['text']),
      isLane: _asBool(json['lane']),
    );
  }
}

class MissionGitInfo {
  const MissionGitInfo({
    this.branch,
    this.baseBranch,
    this.worktreePath,
    this.repo,
  });

  final String? branch;
  final String? baseBranch;
  final String? worktreePath;
  final String? repo;

  factory MissionGitInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return MissionGitInfo(
      branch: _asNullableString(json['branch']),
      baseBranch: _asNullableString(json['base_branch']),
      worktreePath: _asNullableString(json['worktree_path']),
      repo: _asNullableString(json['repo']),
    );
  }
}

class MissionDetail {
  const MissionDetail({
    required this.mission,
    this.events = const [],
    this.lanes = const [],
    this.items = const [],
    this.artifacts = const [],
    this.timeline = const TimelineLayout(),
    this.git = const MissionGitInfo(),
    this.thread = const [],
    this.discussing = false,
    this.discussTerminal,
    this.machineId,
    this.machineName,
    this.machineStatus,
  });

  final MissionSummary mission;
  final List<MissionEvent> events;
  final List<LaneBar> lanes;
  final List<EscalationItem> items;
  final List<ArtifactRef> artifacts;
  final TimelineLayout timeline;
  final MissionGitInfo git;
  final List<DiscussionMessage> thread;
  final bool discussing;
  final String? discussTerminal;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;

  factory MissionDetail.fromJson(Map<String, dynamic> json) {
    final rawArtifacts = _asList(json['artifacts']);
    final artifacts = <ArtifactRef>[];
    for (var i = 0; i < rawArtifacts.length; i++) {
      artifacts.add(ArtifactRef.fromJson(rawArtifacts[i], index: i));
    }
    final mission = MissionSummary.fromJson(json['mission']);
    return MissionDetail(
      mission: mission,
      events: _asList(json['events'])
          .map(MissionEvent.fromJson)
          .toList(growable: false),
      lanes: _asList(json['lanes'])
          .map(LaneBar.fromJson)
          .toList(growable: false),
      items: _asList(json['items'])
          .map(EscalationItem.fromJson)
          .toList(growable: false),
      artifacts: artifacts,
      timeline: TimelineLayout.fromJson(json['timeline']),
      git: MissionGitInfo.fromJson(json['git']),
      thread: _asList(json['thread'])
          .map(DiscussionMessage.fromJson)
          .where((m) => m.text.isNotEmpty)
          .toList(growable: false),
      discussing: _asBool(json['discussing']),
      discussTerminal: _asNullableString(json['discuss_terminal']),
      machineId: _asNullableString(json['machine_id']) ?? mission.machineId,
      machineName: _asNullableString(json['machine_name']) ?? mission.machineName,
      machineStatus:
          _asNullableString(json['machine_status']) ?? mission.machineStatus,
    );
  }
}

double? _asNullableDouble(dynamic value) {
  if (value == null) return null;
  if (value is double) return value;
  if (value is num) return value.toDouble();
  if (value is String) return double.tryParse(value);
  return null;
}

// ---------------------------------------------------------------------------
// Linear Tickets & Issue Viewer Models (/api/linear/*)
// ---------------------------------------------------------------------------

class LinearIssueSummary {
  const LinearIssueSummary({
    required this.id,
    required this.identifier,
    required this.title,
    this.description,
    this.stateName,
    this.stateType,
    this.stateColor,
    this.priority,
    this.priorityLabel,
    this.assigneeName,
    this.teamKey,
    this.teamName,
    this.labels = const [],
    this.url,
    this.createdAt,
    this.updatedAt,
    this.parentIdentifier,
  });

  final String id;
  final String identifier;
  final String title;
  final String? description;
  final String? stateName;
  final String? stateType;
  final String? stateColor;
  final int? priority;
  final String? priorityLabel;
  final String? assigneeName;
  final String? teamKey;
  final String? teamName;
  final List<String> labels;
  final String? url;
  final String? createdAt;
  final String? updatedAt;
  final String? parentIdentifier;

  String get displayKey => identifier.isNotEmpty ? identifier : id;

  static String? _priorityName(int? p) {
    switch (p) {
      case 1:
        return 'Urgent';
      case 2:
        return 'High';
      case 3:
        return 'Medium';
      case 4:
        return 'Low';
      default:
        return null;
    }
  }

  factory LinearIssueSummary.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final stateMap = _asMap(json['state']);
    final assigneeMap = _asMap(json['assignee']);
    final teamMap = _asMap(json['team']);
    final parentMap = _asMap(json['parent']);

    final rawLabels = _asList(json['labels']);
    final labels = <String>[];
    for (final entry in rawLabels) {
      if (entry is String && entry.isNotEmpty) {
        labels.add(entry);
      } else if (entry is Map) {
        final name = _asNullableString(entry['name']);
        if (name != null) labels.add(name);
      }
    }

    final prio = _asNullableInt(json['priority']);
    final prioLabel = _asNullableString(json['priorityLabel']) ??
        _asNullableString(json['priority_label']) ??
        _priorityName(prio);

    final stateName = _asNullableString(stateMap['name']) ??
        (json['state'] is String ? _asNullableString(json['state']) : null) ??
        _asNullableString(json['stateName']) ??
        _asNullableString(json['state_name']);
    final stateType = _asNullableString(stateMap['type']) ??
        _asNullableString(json['stateType']) ??
        _asNullableString(json['state_type']);
    final stateColor = _asNullableString(stateMap['color']) ??
        _asNullableString(json['stateColor']);

    final assigneeName = _asNullableString(assigneeMap['name']) ??
        _asNullableString(assigneeMap['displayName']) ??
        (json['assignee'] is String
            ? _asNullableString(json['assignee'])
            : null) ??
        _asNullableString(json['assigneeName']);

    final teamKey = _asNullableString(teamMap['key']) ??
        _asNullableString(json['teamKey']) ??
        _asNullableString(json['team_key']);
    final teamName = _asNullableString(teamMap['name']) ??
        (json['team'] is String ? _asNullableString(json['team']) : null) ??
        _asNullableString(json['teamName']);

    final identifier = _asString(json['identifier'] ?? json['key']);
    final id = _asString(json['id'], identifier);

    return LinearIssueSummary(
      id: id,
      identifier: identifier.isNotEmpty ? identifier : id,
      title: _asString(json['title'], '(Untitled)'),
      description: _asNullableString(json['description']),
      stateName: stateName,
      stateType: stateType,
      stateColor: stateColor,
      priority: prio,
      priorityLabel: prioLabel,
      assigneeName: assigneeName,
      teamKey: teamKey,
      teamName: teamName,
      labels: labels,
      url: _asNullableString(json['url']),
      createdAt: _asNullableString(json['createdAt'] ?? json['created_at']),
      updatedAt: _asNullableString(json['updatedAt'] ?? json['updated_at']),
      parentIdentifier: _asNullableString(parentMap['identifier']),
    );
  }
}

class LinearListResult {
  const LinearListResult({
    this.issues = const [],
    this.truncated = false,
    this.fetchedAt,
  });

  final List<LinearIssueSummary> issues;
  final bool truncated;
  final String? fetchedAt;

  factory LinearListResult.fromJson(Map<String, dynamic> json) {
    return LinearListResult(
      issues: _asList(json['issues'])
          .map(LinearIssueSummary.fromJson)
          .toList(growable: false),
      truncated: _asBool(json['truncated']),
      fetchedAt: _asNullableString(json['fetched_at']),
    );
  }
}

class LinearComment {
  const LinearComment({
    required this.id,
    required this.body,
    this.authorName,
    this.createdAt,
    this.updatedAt,
  });

  final String id;
  final String body;
  final String? authorName;
  final String? createdAt;
  final String? updatedAt;

  factory LinearComment.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final user = _asMap(json['user']);
    final author = _asNullableString(user['name']) ??
        _asNullableString(user['displayName']) ??
        _asNullableString(json['author']) ??
        _asNullableString(json['userName']);
    return LinearComment(
      id: _asString(json['id']),
      body: _asString(json['body']),
      authorName: author,
      createdAt: _asNullableString(json['createdAt'] ?? json['created_at']),
      updatedAt: _asNullableString(json['updatedAt'] ?? json['updated_at']),
    );
  }
}

class LinearAttachment {
  const LinearAttachment({
    required this.id,
    required this.title,
    this.subtitle,
    this.url,
    this.sourceType,
  });

  final String id;
  final String title;
  final String? subtitle;
  final String? url;
  final String? sourceType;

  factory LinearAttachment.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return LinearAttachment(
      id: _asString(json['id']),
      title: _asString(json['title'], _asString(json['url'], 'Attachment')),
      subtitle: _asNullableString(json['subtitle']),
      url: _asNullableString(json['url']),
      sourceType: _asNullableString(json['sourceType'] ?? json['source_type']),
    );
  }
}

class LinearRelation {
  const LinearRelation({
    required this.id,
    required this.type,
    required this.relatedIdentifier,
    this.relatedTitle,
    this.relatedState,
  });

  final String id;
  final String type;
  final String relatedIdentifier;
  final String? relatedTitle;
  final String? relatedState;

  factory LinearRelation.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final related = _asMap(json['relatedIssue'] ?? json['issue']);
    final stateMap = _asMap(related['state']);
    return LinearRelation(
      id: _asString(json['id']),
      type: _asString(json['type'], 'related'),
      relatedIdentifier: _asString(
        related['identifier'] ?? json['identifier'],
        _asString(related['id']),
      ),
      relatedTitle: _asNullableString(related['title'] ?? json['title']),
      relatedState: _asNullableString(stateMap['name']) ??
          (related['state'] is String
              ? _asNullableString(related['state'])
              : null),
    );
  }
}

class LinearIssueDetail {
  const LinearIssueDetail({
    required this.issue,
    this.comments = const [],
    this.children = const [],
    this.attachments = const [],
    this.relations = const [],
    this.fetchedAt,
  });

  final LinearIssueSummary issue;
  final List<LinearComment> comments;
  final List<LinearIssueSummary> children;
  final List<LinearAttachment> attachments;
  final List<LinearRelation> relations;
  final String? fetchedAt;

  factory LinearIssueDetail.fromJson(Map<String, dynamic> json) {
    return LinearIssueDetail(
      issue: LinearIssueSummary.fromJson(json['issue']),
      comments: _asList(json['comments'])
          .map(LinearComment.fromJson)
          .toList(growable: false),
      children: _asList(json['children'])
          .map(LinearIssueSummary.fromJson)
          .toList(growable: false),
      attachments: _asList(json['attachments'])
          .map(LinearAttachment.fromJson)
          .toList(growable: false),
      relations: _asList(json['relations'])
          .map(LinearRelation.fromJson)
          .toList(growable: false),
      fetchedAt: _asNullableString(json['fetched_at']),
    );
  }
}

// ---------------------------------------------------------------------------
// Factory Health, Precheck A/B & Proposals Models (/api/health, /api/proposals)
// ---------------------------------------------------------------------------

class HealthStripMetric {
  const HealthStripMetric({
    required this.key,
    required this.label,
    this.value,
    this.unit = '',
    this.detail = '',
    this.series = const [],
  });

  final String key;
  final String label;
  final double? value;
  final String unit;
  final String detail;
  final List<double> series;

  String get formattedValue {
    if (value == null) return '—';
    final v = value!;
    final isWhole = v == v.roundToDouble();
    final numStr = isWhole ? v.toInt().toString() : v.toStringAsFixed(1);
    return unit.isEmpty ? numStr : '$numStr$unit';
  }

  factory HealthStripMetric.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final rawSeries = _asList(json['series']);
    final series = <double>[];
    for (final item in rawSeries) {
      final d = _asNullableDouble(item);
      if (d != null) series.add(d);
    }
    return HealthStripMetric(
      key: _asString(json['key']),
      label: _asString(json['label']),
      value: _asNullableDouble(json['value']),
      unit: _asString(json['unit']),
      detail: _asString(json['detail']),
      series: series,
    );
  }
}

class HealthFailureGroup {
  const HealthFailureGroup({
    required this.station,
    required this.cause,
    required this.count,
    this.lineIds = const [],
    this.lastTicket,
    this.lastAt,
    this.lastDetail,
  });

  final String station;
  final String cause;
  final int count;
  final List<String> lineIds;
  final String? lastTicket;
  final String? lastAt;
  final String? lastDetail;

  factory HealthFailureGroup.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final last = _asMap(json['last']);
    return HealthFailureGroup(
      station: _asString(json['station']),
      cause: _asString(json['cause']),
      count: _asInt(json['count'], 0),
      lineIds: _asStringList(json['line_ids']),
      lastTicket: _asNullableString(last['ticket']),
      lastAt: _asNullableString(last['at']),
      lastDetail: _asNullableString(last['detail']),
    );
  }
}

class HealthSummary {
  const HealthSummary({
    this.n = 0,
    this.total = 0,
    this.enough = false,
    this.windowDays = 30,
    this.strip = const [],
    this.failures = const [],
  });

  final int n;
  final int total;
  final bool enough;
  final int windowDays;
  final List<HealthStripMetric> strip;
  final List<HealthFailureGroup> failures;

  factory HealthSummary.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return HealthSummary(
      n: _asInt(json['n'], 0),
      total: _asInt(json['total'], 0),
      enough: _asBool(json['enough']),
      windowDays: _asInt(json['window_days'], 30),
      strip: _asList(json['strip'])
          .map(HealthStripMetric.fromJson)
          .toList(growable: false),
      failures: _asList(json['failures'])
          .map(HealthFailureGroup.fromJson)
          .toList(growable: false),
    );
  }
}

class MetricLine {
  const MetricLine({
    required this.id,
    this.at,
    this.mergedAt,
    this.missionSlug,
    this.missionId,
    this.missionTicket,
    this.missionTitle,
    this.prNumber,
    this.prUrl,
    this.prOpenToMergeMin,
    this.wallMinutes,
    this.agentMinutes,
    this.reviewFixRounds,
    this.greptile,
    this.validateResult,
    this.validatePhucVerdict,
    this.riskAgent,
    this.riskPhuc,
    this.handoffScore,
    this.precheckGate,
    this.precheckMethod,
    this.precheckSurface,
    this.precheckKind,
    this.precheckDurationSec,
    this.precheckBugsFound,
    this.precheckUiDefectsFound,
    this.precheckFalsePositives,
    this.precheckQaEscapes,
    this.precheckCoveragePct,
    this.reverted = false,
    this.tokens,
    this.machineId,
    this.machineName,
  });

  final String id;
  final String? at;
  final String? mergedAt;
  final String? missionSlug;
  final String? missionId;
  final String? missionTicket;
  final String? missionTitle;
  final int? prNumber;
  final String? prUrl;
  final double? prOpenToMergeMin;
  final double? wallMinutes;
  final double? agentMinutes;
  final int? reviewFixRounds;
  final String? greptile;
  final String? validateResult;
  final String? validatePhucVerdict;
  final String? riskAgent;
  final String? riskPhuc;
  final double? handoffScore;
  final String? precheckGate;
  final String? precheckMethod;
  final String? precheckSurface;
  final String? precheckKind;
  final double? precheckDurationSec;
  final int? precheckBugsFound;
  final int? precheckUiDefectsFound;
  final int? precheckFalsePositives;
  final int? precheckQaEscapes;
  final double? precheckCoveragePct;
  final bool reverted;
  final int? tokens;
  final String? machineId;
  final String? machineName;

  String get displayLabel {
    if (missionTicket != null && missionTicket!.isNotEmpty) {
      return missionTicket!;
    }
    if (missionTitle != null && missionTitle!.isNotEmpty) return missionTitle!;
    return missionId ?? id;
  }

  factory MetricLine.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final mission = _asMap(json['mission']);
    final pr = _asMap(json['pr']);
    final validate = _asMap(json['validate']);
    final risk = _asMap(json['risk']);
    final precheck = _asMap(json['precheck']);
    final method = _asNullableString(json['precheck_method']) ??
        _asNullableString(precheck['method']);

    return MetricLine(
      id: _asString(json['id']),
      at: _asNullableString(json['at']),
      mergedAt: _asNullableString(json['merged_at']),
      missionSlug: _asNullableString(mission['repo_slug']),
      missionId: _asNullableString(mission['id']),
      missionTicket: _asNullableString(mission['ticket']),
      missionTitle: _asNullableString(mission['title']),
      prNumber: _asNullableInt(pr['number']),
      prUrl: _asNullableString(pr['url']),
      prOpenToMergeMin: _asNullableDouble(json['pr_open_to_merge_min']),
      wallMinutes: _asNullableDouble(json['wall_minutes']),
      agentMinutes: _asNullableDouble(json['agent_minutes']),
      reviewFixRounds: _asNullableInt(json['review_fix_rounds']),
      greptile: _asNullableString(json['greptile']),
      validateResult: _asNullableString(validate['result']),
      validatePhucVerdict: _asNullableString(validate['phuc_verdict']),
      riskAgent: _asNullableString(risk['agent']),
      riskPhuc: _asNullableString(risk['phuc']),
      handoffScore: _asNullableDouble(json['handoff_score']),
      precheckGate: _asNullableString(json['precheck_gate']),
      precheckMethod: method,
      precheckSurface: _asNullableString(precheck['surface']),
      precheckKind: _asNullableString(precheck['kind']),
      precheckDurationSec: _asNullableDouble(precheck['duration_sec']),
      precheckBugsFound: _asNullableInt(precheck['bugs_found']),
      precheckUiDefectsFound: _asNullableInt(precheck['ui_defects_found']),
      precheckFalsePositives: _asNullableInt(precheck['false_positives']),
      precheckQaEscapes: _asNullableInt(precheck['qa_escapes']),
      precheckCoveragePct: _asNullableDouble(precheck['expecteds_covered_pct']),
      reverted: json['reverted'] != null && json['reverted'] != false,
      tokens: _asNullableInt(json['tokens']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
    );
  }
}

class PrecheckMethodStats {
  const PrecheckMethodStats({
    this.runs = 0,
    this.medianDurationSec,
    this.bugsFound = 0,
    this.avgBugsPerRun,
    this.uiDefectsFound = 0,
    this.falsePositives = 0,
    this.qaEscapes,
    this.medianCoveragePct,
    this.greenRate,
    this.redRate,
    this.blockedRate,
    this.humanInterruptRate,
    this.bugsPerHour,
  });

  final int runs;
  final double? medianDurationSec;
  final int bugsFound;
  final double? avgBugsPerRun;
  final int uiDefectsFound;
  final int falsePositives;
  final int? qaEscapes;
  final double? medianCoveragePct;
  final int? greenRate;
  final int? redRate;
  final int? blockedRate;
  final int? humanInterruptRate;
  final double? bugsPerHour;

  factory PrecheckMethodStats.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return PrecheckMethodStats(
      runs: _asInt(json['runs'], 0),
      medianDurationSec: _asNullableDouble(json['median_duration_sec']),
      bugsFound: _asInt(json['bugs_found'], 0),
      avgBugsPerRun: _asNullableDouble(json['avg_bugs_per_run']),
      uiDefectsFound: _asInt(json['ui_defects_found'], 0),
      falsePositives: _asInt(json['false_positives'], 0),
      qaEscapes: _asNullableInt(json['qa_escapes']),
      medianCoveragePct: _asNullableDouble(json['median_coverage_pct']),
      greenRate: _asNullableInt(json['green_rate']),
      redRate: _asNullableInt(json['red_rate']),
      blockedRate: _asNullableInt(json['blocked_rate']),
      humanInterruptRate: _asNullableInt(json['human_interrupt_rate']),
      bugsPerHour: _asNullableDouble(json['bugs_per_hour']),
    );
  }

  static double? _median(List<double> xs) {
    if (xs.isEmpty) return null;
    final sorted = [...xs]..sort();
    final mid = sorted.length ~/ 2;
    return sorted.length.isOdd
        ? sorted[mid]
        : (sorted[mid - 1] + sorted[mid]) / 2.0;
  }

  factory PrecheckMethodStats.fromLines(List<MetricLine> lines) {
    final n = lines.length;
    if (n == 0) return const PrecheckMethodStats();
    final durations = <double>[];
    final coverages = <double>[];
    int bugs = 0;
    int uiDefects = 0;
    int falsePos = 0;
    int qaEscapesSum = 0;
    bool hasQaEscapes = false;
    int green = 0;
    int red = 0;
    int blocked = 0;
    int interrupt = 0;
    double timedSec = 0;
    int timedBugs = 0;

    for (final l in lines) {
      if (l.precheckDurationSec != null) {
        durations.add(l.precheckDurationSec!);
        timedSec += l.precheckDurationSec!;
        timedBugs += l.precheckBugsFound ?? 0;
      }
      if (l.precheckCoveragePct != null) {
        coverages.add(l.precheckCoveragePct!);
      }
      bugs += l.precheckBugsFound ?? 0;
      uiDefects += l.precheckUiDefectsFound ?? 0;
      falsePos += l.precheckFalsePositives ?? 0;
      if (l.precheckQaEscapes != null) {
        qaEscapesSum += l.precheckQaEscapes!;
        hasQaEscapes = true;
      }
      final g = l.precheckGate;
      if (g == 'GREEN' || g == 'skipped') {
        green++;
      } else if (g != null && g.isNotEmpty) {
        interrupt++;
        if (g == 'RED') red++;
        if (g == 'BLOCKED') blocked++;
      }
    }

    return PrecheckMethodStats(
      runs: n,
      medianDurationSec: _median(durations),
      bugsFound: bugs,
      avgBugsPerRun: double.parse((bugs / n).toStringAsFixed(1)),
      uiDefectsFound: uiDefects,
      falsePositives: falsePos,
      qaEscapes: hasQaEscapes ? qaEscapesSum : null,
      medianCoveragePct: _median(coverages),
      greenRate: ((green / n) * 100).round(),
      redRate: ((red / n) * 100).round(),
      blockedRate: ((blocked / n) * 100).round(),
      humanInterruptRate: ((interrupt / n) * 100).round(),
      bugsPerHour: timedSec > 0
          ? double.parse((timedBugs / (timedSec / 3600.0)).toStringAsFixed(1))
          : null,
    );
  }
}

class PrecheckAbPair {
  const PrecheckAbPair({
    this.autogate = const PrecheckMethodStats(),
    this.wbAiCheck = const PrecheckMethodStats(),
  });

  final PrecheckMethodStats autogate;
  final PrecheckMethodStats wbAiCheck;

  int get totalRuns => autogate.runs + wbAiCheck.runs;

  factory PrecheckAbPair.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return PrecheckAbPair(
      autogate: PrecheckMethodStats.fromJson(json['autogate']),
      wbAiCheck: PrecheckMethodStats.fromJson(json['wb-ai-check']),
    );
  }
}

class PrecheckAbSummary {
  const PrecheckAbSummary({
    this.methods = const PrecheckAbPair(),
    this.byFilter = const {},
  });

  final PrecheckAbPair methods;
  final Map<String, PrecheckAbPair> byFilter;

  bool get hasData => methods.totalRuns > 0;

  PrecheckAbPair forFilter(String surface, String kind) {
    final key = '$surface|$kind';
    return byFilter[key] ??
        (surface == 'all' && kind == 'all' ? methods : const PrecheckAbPair());
  }

  factory PrecheckAbSummary.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final rawByFilter = _asMap(json['by_filter']);
    final byFilter = <String, PrecheckAbPair>{};
    for (final entry in rawByFilter.entries) {
      byFilter[entry.key] = PrecheckAbPair.fromJson(entry.value);
    }
    return PrecheckAbSummary(
      methods: PrecheckAbPair.fromJson(json['methods']),
      byFilter: byFilter,
    );
  }

  /// Client-side fallback when a Hub server omits `precheck_ab` in /api/health.
  factory PrecheckAbSummary.fromLines(List<MetricLine> lines) {
    final tagged = lines
        .where(
          (l) =>
              l.precheckMethod == 'autogate' ||
              l.precheckMethod == 'wb-ai-check',
        )
        .toList(growable: false);

    PrecheckAbPair pairFor(List<MetricLine> subset) {
      return PrecheckAbPair(
        autogate: PrecheckMethodStats.fromLines(
          subset.where((l) => l.precheckMethod == 'autogate').toList(),
        ),
        wbAiCheck: PrecheckMethodStats.fromLines(
          subset.where((l) => l.precheckMethod == 'wb-ai-check').toList(),
        ),
      );
    }

    final byFilter = <String, PrecheckAbPair>{};
    for (final surface in const ['all', 'field', 'web', 'both']) {
      for (final kind in const ['all', 'bug', 'feature']) {
        final subset = tagged.where((l) {
          final okSurface = surface == 'all' || l.precheckSurface == surface;
          final okKind = kind == 'all' || l.precheckKind == kind;
          return okSurface && okKind;
        }).toList(growable: false);
        byFilter['$surface|$kind'] = pairFor(subset);
      }
    }

    return PrecheckAbSummary(
      methods: byFilter['all|all'] ?? const PrecheckAbPair(),
      byFilter: byFilter,
    );
  }
}

class EvalScoreRun {
  const EvalScoreRun({
    required this.run,
    required this.passed,
    required this.total,
    required this.pct,
  });

  final String run;
  final int passed;
  final int total;
  final double pct;

  factory EvalScoreRun.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return EvalScoreRun(
      run: _asString(json['run']),
      passed: _asInt(json['passed'], 0),
      total: _asInt(json['total'], 0),
      pct: _asDouble(json['pct'], 0),
    );
  }
}

class EvalSuite {
  const EvalSuite({required this.name, this.runs = const []});

  final String name;
  final List<EvalScoreRun> runs;

  EvalScoreRun? get latest => runs.isEmpty ? null : runs.first;

  factory EvalSuite.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return EvalSuite(
      name: _asString(json['name']),
      runs: _asList(json['runs'])
          .map(EvalScoreRun.fromJson)
          .toList(growable: false),
    );
  }
}

class HealthData {
  const HealthData({
    this.lines = const [],
    this.summary = const HealthSummary(),
    this.evals = const [],
    this.precheckAb = const PrecheckAbSummary(),
  });

  final List<MetricLine> lines;
  final HealthSummary summary;
  final List<EvalSuite> evals;
  final PrecheckAbSummary precheckAb;

  factory HealthData.fromJson(Map<String, dynamic> json) {
    final lines = _asList(json['lines'])
        .map(MetricLine.fromJson)
        .toList(growable: false);
    final precheckAb = json['precheck_ab'] != null
        ? PrecheckAbSummary.fromJson(json['precheck_ab'])
        : PrecheckAbSummary.fromLines(lines);
    return HealthData(
      lines: lines,
      summary: HealthSummary.fromJson(json['summary']),
      evals: _asList(json['evals'])
          .map(EvalSuite.fromJson)
          .toList(growable: false),
      precheckAb: precheckAb,
    );
  }
}

class ProposalItem {
  const ProposalItem({
    required this.id,
    this.created,
    this.updated,
    required this.title,
    this.why = '',
    this.evidence = const [],
    this.target,
    this.diffPath,
    required this.status,
    this.decisionAt,
    this.decisionNote,
    this.machineId,
    this.machineName,
  });

  final String id;
  final String? created;
  final String? updated;
  final String title;
  final String why;
  final List<String> evidence;
  final String? target;
  final String? diffPath;
  final String status; // needs_review | approved | rejected
  final String? decisionAt;
  final String? decisionNote;
  final String? machineId;
  final String? machineName;

  bool get isNeedsReview => status == 'needs_review';

  factory ProposalItem.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final decision = _asMap(json['decision']);
    return ProposalItem(
      id: _asString(json['id']),
      created: _asNullableString(json['created']),
      updated: _asNullableString(json['updated']),
      title: _asString(json['title']),
      why: _asString(json['why']),
      evidence: _asStringList(json['evidence']),
      target: _asNullableString(json['target']),
      diffPath: _asNullableString(json['diff_path']),
      status: _asString(json['status'], 'needs_review'),
      decisionAt: _asNullableString(decision['at']),
      decisionNote: _asNullableString(decision['note']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
    );
  }
}
