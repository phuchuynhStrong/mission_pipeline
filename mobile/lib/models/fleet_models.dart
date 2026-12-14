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

class BootstrapInfo {
  const BootstrapInfo({
    required this.apiVersion,
    required this.mode,
    required this.features,
    this.device,
  });

  final int apiVersion;
  final String mode;
  final Map<String, bool> features;
  final Map<String, dynamic>? device;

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

class MissionSummary {
  const MissionSummary({
    required this.repoSlug,
    required this.id,
    this.ticket,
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
  });

  final String repoSlug;
  final String id;
  final String? ticket;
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
    this.machineId,
    this.machineName,
    this.machineStatus,
    this.missionsCount = 0,
  });

  final String repoSlug;
  final String id;
  final String? ticket;
  final String? title;
  final String? stage;
  final String? status;
  final String? updated;
  final bool terminal;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;
  final int missionsCount;

  String get displayTitle {
    if (title != null && title!.isNotEmpty) return title!;
    if (ticket != null && ticket!.isNotEmpty) return ticket!;
    return id;
  }

  factory EpicSummary.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final missions = _asList(json['missions']);
    return EpicSummary(
      repoSlug: _asString(json['repo_slug']),
      id: _asString(json['id']),
      ticket: _asNullableString(json['ticket']),
      title: _asNullableString(json['title']),
      stage: _asNullableString(json['stage']),
      status: _asNullableString(json['status']),
      updated: _asNullableString(json['updated']),
      terminal: _asBool(json['terminal']),
      machineId: _asNullableString(json['machine_id']),
      machineName: _asNullableString(json['machine_name']),
      machineStatus: _asNullableString(json['machine_status']),
      missionsCount: missions.isNotEmpty
          ? missions.length
          : _asInt(json['missions_count'], 0),
    );
  }
}

class DiscussionMessage {
  const DiscussionMessage({
    required this.id,
    required this.text,
    this.at,
    this.from,
  });

  final String id;
  final String text;
  final String? at;
  final String? from;

  factory DiscussionMessage.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return DiscussionMessage(
      id: _asString(json['id']),
      text: _asString(json['text']),
      at: _asNullableString(json['at']),
      from: _asNullableString(json['from']),
    );
  }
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
    required this.question,
    this.options = const [],
    this.recommendation,
    this.detailPath,
    required this.status,
    this.answerText,
    this.answerAt,
    this.closedReason,
    this.discussion = const [],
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
  final String question;
  final List<String> options;
  final String? recommendation;
  final String? detailPath;
  final String status; // open | sending | answered | delivery_failed | closed
  final String? answerText;
  final String? answerAt;
  final String? closedReason;
  final List<DiscussionMessage> discussion;
  final String? machineId;
  final String? machineName;
  final String? machineStatus;

  bool get isClaimable => status == 'open' || status == 'delivery_failed';
  bool get hasDetail => detailPath != null && detailPath!.isNotEmpty;

  factory EscalationItem.fromJson(dynamic raw) {
    final json = _asMap(raw);
    final mission = _asMap(json['mission']);
    final answer = _asMap(json['answer']);
    return EscalationItem(
      id: _asString(json['id']),
      created: _asNullableString(json['created']),
      updated: _asNullableString(json['updated']),
      station: _asString(json['station'], 'escalation'),
      missionSlug: _asNullableString(mission['repo_slug']),
      missionId: _asNullableString(mission['id']),
      missionTicket: _asNullableString(mission['ticket']),
      missionTitle: _asNullableString(mission['title']),
      question: _asString(json['question']),
      options: _asStringList(json['options']),
      recommendation: _asNullableString(json['recommendation']),
      detailPath: _asNullableString(json['detail_path']),
      status: _asString(json['status'], 'open'),
      answerText: _asNullableString(answer['text']),
      answerAt: _asNullableString(answer['at']),
      closedReason: _asNullableString(json['closed_reason']),
      discussion: _asList(json['discussion'])
          .map(DiscussionMessage.fromJson)
          .toList(growable: false),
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
    this.machineId,
    this.machineName,
  });

  final String id;
  final String? kind;
  final String text;
  final String? at;
  final String? machineId;
  final String? machineName;

  factory NoticeInfo.fromJson(dynamic raw) {
    final json = _asMap(raw);
    return NoticeInfo(
      id: _asString(json['id']),
      kind: _asNullableString(json['kind']),
      text: _asString(json['text'] ?? json['message']),
      at: _asNullableString(json['at']),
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
      machineId: _asNullableString(json['machine_id']) ?? mission.machineId,
      machineName: _asNullableString(json['machine_name']) ?? mission.machineName,
      machineStatus:
          _asNullableString(json['machine_status']) ?? mission.machineStatus,
    );
  }
}
