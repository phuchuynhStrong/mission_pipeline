import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'mission_detail_screen.dart';

enum _MissionStatusFilter { all, active, waiting, done }

/// Linear-style Missions & Queue list — monochrome header action, calm
/// hairline issue rows, whisper-thin stage progress, and streamlined Launch Sheet.
class MissionsScreen extends StatefulWidget {
  const MissionsScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<MissionsScreen> createState() => _MissionsScreenState();
}

class _MissionsScreenState extends State<MissionsScreen> {
  final _searchController = TextEditingController();
  String _query = '';
  _MissionStatusFilter _statusFilter = _MissionStatusFilter.all;

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  bool _matchesQuery(String? a, String? b, String? c, String? d) {
    if (_query.isEmpty) return true;
    final q = _query.toLowerCase();
    return (a?.toLowerCase().contains(q) ?? false) ||
        (b?.toLowerCase().contains(q) ?? false) ||
        (c?.toLowerCase().contains(q) ?? false) ||
        (d?.toLowerCase().contains(q) ?? false);
  }

  bool _matchesStatus(MissionSummary m) {
    switch (_statusFilter) {
      case _MissionStatusFilter.all:
        return true;
      case _MissionStatusFilter.active:
        return !m.terminal;
      case _MissionStatusFilter.waiting:
        return m.waiting;
      case _MissionStatusFilter.done:
        return m.terminal;
    }
  }

  Future<void> _openLaunchSheet() async {
    await showLaunchMissionSheet(context, widget.store);
  }

  Future<void> _assignQueueItem(QueuedMission q) async {
    final online = widget.store.state.machines
        .where((m) => m.isOnline)
        .toList(growable: false);
    String? chosenMachineId;
    if (online.length > 1) {
      chosenMachineId = await showDialog<String>(
        context: context,
        builder: (ctx) => SimpleDialog(
          title: const Text('Assign to Mac'),
          children: [
            SimpleDialogOption(
              onPressed: () => Navigator.pop(ctx, ''),
              child: const Text('Auto-select (Scheduler Policy)'),
            ),
            ...online.map(
              (m) => SimpleDialogOption(
                onPressed: () => Navigator.pop(ctx, m.id),
                child: Text('${m.name} (${m.activeMissions} active)'),
              ),
            ),
          ],
        ),
      );
      if (chosenMachineId == null) return;
    }
    HapticFeedback.mediumImpact();
    try {
      await widget.store.assignQueuedMission(
        q.id,
        machineId:
            (chosenMachineId != null && chosenMachineId.isNotEmpty)
                ? chosenMachineId
                : null,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Assigned ${q.displayLabel}')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Assign failed: $e')),
        );
      }
    }
  }

  Future<void> _cancelQueueItem(QueuedMission q) async {
    HapticFeedback.lightImpact();
    try {
      await widget.store.cancelQueuedMission(q.id);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Cancelled ${q.displayLabel}')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Cancel failed: $e')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final store = widget.store;
        final p = FleetPalette.of(context);
        final machines = store.state.machines;
        final queue = store.state.queue;
        final missions = store.state.missions
            .where(
              (m) =>
                  _matchesStatus(m) &&
                  _matchesQuery(m.title, m.ticket, m.repoSlug, m.stage),
            )
            .toList(growable: false);
        final epics = store.state.epics
            .where(
              (e) => _matchesQuery(e.title, e.ticket, e.repoSlug, e.stage),
            )
            .toList(growable: false);

        return Scaffold(
          appBar: AppBar(
            title: const Text('Missions'),
            actions: [
              LinearButton(
                key: const Key('missions_launch_fab'),
                label: 'Launch',
                icon: Icons.add_rounded,
                compact: true,
                onPressed: _openLaunchSheet,
              ),
              const SizedBox(width: 4),
              IconButton(
                tooltip: 'Refresh',
                onPressed: store.loading
                    ? null
                    : () => store.refresh(bypassEtag: true),
                icon: const Icon(Icons.refresh_rounded, size: 19),
              ),
              const SizedBox(width: 8),
            ],
          ),
          body: AdaptivePageBody(
            child: RefreshIndicator(
              onRefresh: () => store.refresh(bypassEtag: true),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(20, 6, 20, 36),
                children: [
                  // Minimal recessed search input
                  TextField(
                    key: const Key('missions_search_field'),
                    controller: _searchController,
                    style: TextStyle(fontSize: 13.5, color: p.textPrimary),
                    decoration: InputDecoration(
                      hintText: 'Filter missions, tickets, repos...',
                      prefixIcon: Icon(
                        Icons.search_rounded,
                        size: 18,
                        color: p.textTertiary,
                      ),
                      suffixIcon: _query.isNotEmpty
                          ? IconButton(
                              onPressed: () {
                                _searchController.clear();
                                setState(() => _query = '');
                              },
                              icon: Icon(
                                Icons.close_rounded,
                                size: 16,
                                color: p.textTertiary,
                              ),
                            )
                          : null,
                    ),
                    onChanged: (v) => setState(() => _query = v.trim()),
                  ),
                  const SizedBox(height: 14),

                  // Clean underline/minimal text tabs + Mac filter
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        ..._MissionStatusFilter.values.map((f) {
                          final selected = _statusFilter == f;
                          final label = switch (f) {
                            _MissionStatusFilter.all => 'All',
                            _MissionStatusFilter.active => 'Active',
                            _MissionStatusFilter.waiting => 'Waiting',
                            _MissionStatusFilter.done => 'Done',
                          };
                          return Padding(
                            padding: const EdgeInsets.only(right: 4),
                            child: _QuietFilterTab(
                              label: label,
                              selected: selected,
                              onTap: () {
                                HapticFeedback.selectionClick();
                                setState(() => _statusFilter = f);
                              },
                            ),
                          );
                        }),
                        if (machines.isNotEmpty) ...[
                          Container(
                            height: 14,
                            width: 1,
                            margin: const EdgeInsets.symmetric(horizontal: 10),
                            color: p.border,
                          ),
                          _QuietFilterTab(
                            label: 'All Macs',
                            selected: store.machineFilter == null,
                            onTap: () {
                              HapticFeedback.selectionClick();
                              store.setMachineFilter(null);
                            },
                          ),
                          const SizedBox(width: 4),
                          ...machines.map(
                            (m) => Padding(
                              padding: const EdgeInsets.only(right: 4),
                              child: _QuietFilterTab(
                                key: Key('machine_filter_${m.id}'),
                                label: m.name,
                                dotColor: machineStatusColor(m.status, p),
                                selected: store.machineFilter == m.id,
                                onTap: () {
                                  HapticFeedback.selectionClick();
                                  store.setMachineFilter(m.id);
                                },
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),

                  // Pending Fleet Queue
                  if (queue.isNotEmpty) ...[
                    const SizedBox(height: 22),
                    LinearSectionHeader(
                      title: 'Pending Fleet Queue',
                      count: queue.length,
                    ),
                    LinearGroup(
                      children: queue.map((q) {
                        return Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 14,
                            vertical: 11,
                          ),
                          child: Row(
                            children: [
                              StatusDot(color: p.signalAmber, size: 7),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      q.displayLabel,
                                      style: TextStyle(
                                        fontSize: 13.5,
                                        fontWeight: FontWeight.w500,
                                        color: p.textPrimary,
                                      ),
                                    ),
                                    const SizedBox(height: 2),
                                    Text(
                                      '${q.repo.split('/').last} · ${q.mode} · ${q.status}',
                                      style: TextStyle(
                                        fontSize: 12,
                                        color: p.textTertiary,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                              LinearButton(
                                key: Key('queue_assign_${q.id}'),
                                label: 'Assign',
                                variant: LinearButtonVariant.secondary,
                                compact: true,
                                onPressed: store.actionBusy
                                    ? null
                                    : () => _assignQueueItem(q),
                              ),
                              const SizedBox(width: 4),
                              LinearButton(
                                key: Key('queue_cancel_${q.id}'),
                                label: 'Cancel',
                                variant: LinearButtonVariant.ghost,
                                compact: true,
                                onPressed: store.actionBusy
                                    ? null
                                    : () => _cancelQueueItem(q),
                              ),
                            ],
                          ),
                        );
                      }).toList(),
                    ),
                  ],

                  // Epics
                  if (epics.isNotEmpty) ...[
                    const SizedBox(height: 24),
                    LinearSectionHeader(title: 'Epics', count: epics.length),
                    LinearGroup(
                      children: epics.map((e) {
                        return Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 14,
                            vertical: 12,
                          ),
                          child: Row(
                            children: [
                              Icon(
                                Icons.layers_outlined,
                                size: 16,
                                color: p.textTertiary,
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      e.displayTitle,
                                      style: TextStyle(
                                        fontSize: 14,
                                        fontWeight: FontWeight.w500,
                                        color: p.textPrimary,
                                      ),
                                    ),
                                    const SizedBox(height: 2),
                                    Text(
                                      [
                                        e.repoSlug,
                                        if (e.stage != null) e.stage!,
                                        if (e.missionsCount > 0)
                                          '${e.missionsCount} missions',
                                        if (e.machineName != null)
                                          e.machineName!,
                                      ].join(' · '),
                                      style: TextStyle(
                                        fontSize: 12,
                                        color: p.textTertiary,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        );
                      }).toList(),
                    ),
                  ],

                  // Missions
                  const SizedBox(height: 24),
                  LinearSectionHeader(title: 'Missions', count: missions.length),
                  if (missions.isEmpty)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 20,
                        vertical: 32,
                      ),
                      decoration: BoxDecoration(
                        color: p.surface,
                        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                        border: Border.all(color: p.border),
                      ),
                      child: Column(
                        children: [
                          Text(
                            'No missions match this filter',
                            style: TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w500,
                              color: p.textPrimary,
                            ),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            'Clear your search or launch a new mission.',
                            style: TextStyle(
                              fontSize: 12.5,
                              color: p.textTertiary,
                            ),
                          ),
                        ],
                      ),
                    )
                  else
                    LinearGroup(
                      children: missions.map((m) {
                        final updatedAge = formatIsoAge(m.updated);
                        final dotColor = stageStatusColor(
                          m.stage,
                          m.status,
                          waiting: m.waiting,
                          palette: p,
                        );
                        final meta = <String>[
                          m.repoSlug,
                          if (m.stage != null) m.stage!,
                          if (m.machineName != null) m.machineName!,
                          if (m.prNumber != null) 'PR #${m.prNumber}',
                          if (m.autopilot) 'Autopilot',
                        ];
                        return InkWell(
                          key: Key('mission_card_${m.id}'),
                          onTap: () {
                            Navigator.of(context).push(
                              MaterialPageRoute<void>(
                                builder: (_) => MissionDetailScreen(
                                  store: store,
                                  summary: m,
                                ),
                              ),
                            );
                          },
                          child: Padding(
                            padding: const EdgeInsets.fromLTRB(14, 13, 14, 13),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    StatusDot(
                                      color: dotColor,
                                      size: 7,
                                      glow: m.waiting,
                                    ),
                                    const SizedBox(width: 8),
                                    Text(
                                      m.ticket ?? m.id,
                                      style: TextStyle(
                                        fontSize: 12,
                                        fontFamily: 'monospace',
                                        fontWeight: FontWeight.w500,
                                        color: p.textSecondary,
                                      ),
                                    ),
                                    if (m.waiting) ...[
                                      const SizedBox(width: 8),
                                      Text(
                                        'Waiting for you',
                                        style: TextStyle(
                                          fontSize: 11.5,
                                          fontWeight: FontWeight.w500,
                                          color: p.signalAmber,
                                        ),
                                      ),
                                    ],
                                    const Spacer(),
                                    if (updatedAge != null)
                                      Text(
                                        updatedAge,
                                        style: TextStyle(
                                          fontSize: 12,
                                          color: p.textTertiary,
                                          fontFeatures: const [
                                            FontFeature.tabularFigures(),
                                          ],
                                        ),
                                      ),
                                  ],
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  m.displayTitle,
                                  style: TextStyle(
                                    fontSize: 14.5,
                                    fontWeight: FontWeight.w500,
                                    letterSpacing: -0.15,
                                    color: p.textPrimary,
                                  ),
                                ),
                                const SizedBox(height: 5),
                                Text(
                                  meta.join(' · '),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    fontSize: 12,
                                    color: p.textTertiary,
                                  ),
                                ),
                                if (m.stagesOrder.isNotEmpty) ...[
                                  const SizedBox(height: 10),
                                  StageProgressBar(
                                    stagesOrder: m.stagesOrder,
                                    stagesSummary: m.stagesSummary,
                                    currentStage: m.stage,
                                    waiting: m.waiting,
                                  ),
                                ],
                              ],
                            ),
                          ),
                        );
                      }).toList(),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}

class _QuietFilterTab extends StatelessWidget {
  const _QuietFilterTab({
    super.key,
    required this.label,
    required this.selected,
    required this.onTap,
    this.dotColor,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;
  final Color? dotColor;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 140),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: selected ? p.surfaceRaised : Colors.transparent,
          borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
          border: Border.all(
            color: selected ? p.border : Colors.transparent,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (dotColor != null) ...[
              StatusDot(color: dotColor!, size: 6),
              const SizedBox(width: 6),
            ],
            Text(
              label,
              style: TextStyle(
                fontSize: 12.5,
                fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                color: selected ? p.textPrimary : p.textSecondary,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

Future<void> showLaunchMissionSheet(
  BuildContext context,
  FleetStore store, {
  String? initialTicket,
  String? initialPrompt,
}) async {
  HapticFeedback.lightImpact();
  await showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (ctx) => _LaunchMissionSheet(
      store: store,
      initialTicket: initialTicket,
      initialPrompt: initialPrompt,
    ),
  );
}

class _LaunchMissionSheet extends StatefulWidget {
  const _LaunchMissionSheet({
    required this.store,
    this.initialTicket,
    this.initialPrompt,
  });

  final FleetStore store;
  final String? initialTicket;
  final String? initialPrompt;

  @override
  State<_LaunchMissionSheet> createState() => _LaunchMissionSheetState();
}

class _LaunchMissionSheetState extends State<_LaunchMissionSheet> {
  final _formKey = GlobalKey<FormState>();
  final _ticketController = TextEditingController();
  final _promptController = TextEditingController();
  final _repoController = TextEditingController();
  final _branchController = TextEditingController();

  String _targetMachineId = '__queue__';
  String _mode = 'normal';
  bool _autopilot = false;
  bool _customRepo = false;
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    if (widget.initialTicket != null && widget.initialTicket!.isNotEmpty) {
      _ticketController.text = widget.initialTicket!;
    }
    if (widget.initialPrompt != null && widget.initialPrompt!.isNotEmpty) {
      _promptController.text = widget.initialPrompt!;
    }
    final online = widget.store.state.machines
        .where((m) => m.isOnline)
        .toList(growable: false);
    if (online.isNotEmpty) {
      _targetMachineId = online.first.id;
    }
    if (widget.store.repos.isNotEmpty) {
      _repoController.text = widget.store.repos.first.path;
      _customRepo = false;
    } else {
      _customRepo = true;
    }
  }

  @override
  void dispose() {
    _ticketController.dispose();
    _promptController.dispose();
    _repoController.dispose();
    _branchController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_ticketController.text.trim().isEmpty &&
        _promptController.text.trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter a Ticket ID or a Prompt')),
      );
      return;
    }
    HapticFeedback.mediumImpact();
    setState(() => _submitting = true);
    try {
      await widget.store.launchMission(
        machineId: _targetMachineId,
        ticket: _ticketController.text.trim(),
        prompt: _promptController.text.trim(),
        repo: _repoController.text.trim(),
        baseBranch: _branchController.text.trim(),
        autopilot: _autopilot,
        mode: _mode,
      );
      if (mounted) {
        Navigator.pop(context);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              _targetMachineId == '__queue__'
                  ? 'Enqueued to Fleet Queue'
                  : 'Mission dispatched to $_targetMachineId',
            ),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Launch failed: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final onlineMachines = widget.store.state.machines
        .where((m) => m.isOnline)
        .toList(growable: false);
    final repos = widget.store.repos;
    final bottomInset = MediaQuery.of(context).viewInsets.bottom;

    return Padding(
      padding: EdgeInsets.fromLTRB(20, 4, 20, bottomInset + 22),
      child: SingleChildScrollView(
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Launch Mission',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 18),
              LinearLabeledField(
                label: 'Target',
                child: DropdownButtonFormField<String>(
                  key: const Key('launch_target_dropdown'),
                  initialValue: _targetMachineId,
                  items: [
                    const DropdownMenuItem(
                      value: '__queue__',
                      child: Text('Fleet Queue (Auto-dispatch)'),
                    ),
                    ...onlineMachines.map(
                      (m) => DropdownMenuItem(
                        value: m.id,
                        child: Text('${m.name} (${m.activeMissions} active)'),
                      ),
                    ),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _targetMachineId = v);
                  },
                ),
              ),
              const SizedBox(height: 14),
              LinearLabeledField(
                label: 'Ticket',
                child: TextFormField(
                  key: const Key('launch_ticket_field'),
                  controller: _ticketController,
                  textInputAction: TextInputAction.next,
                  decoration: const InputDecoration(hintText: 'WBS-15469'),
                ),
              ),
              const SizedBox(height: 14),
              LinearLabeledField(
                label: 'Prompt',
                child: TextFormField(
                  key: const Key('launch_prompt_field'),
                  controller: _promptController,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    hintText: 'Describe the mission objective...',
                  ),
                ),
              ),
              const SizedBox(height: 14),
              if (repos.isNotEmpty && !_customRepo)
                LinearLabeledField(
                  label: 'Repository',
                  child: Row(
                    children: [
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          key: const Key('launch_repo_dropdown'),
                          initialValue:
                              repos.any((r) => r.path == _repoController.text)
                                  ? _repoController.text
                                  : repos.first.path,
                          items: repos
                              .map(
                                (r) => DropdownMenuItem(
                                  value: r.path,
                                  child: Text(r.name),
                                ),
                              )
                              .toList(),
                          onChanged: (v) {
                            if (v != null) {
                              setState(() => _repoController.text = v);
                            }
                          },
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton(
                        tooltip: 'Enter custom repo path',
                        onPressed: () => setState(() => _customRepo = true),
                        icon: Icon(
                          Icons.edit_outlined,
                          size: 18,
                          color: p.textSecondary,
                        ),
                      ),
                    ],
                  ),
                )
              else
                LinearLabeledField(
                  label: 'Repo Path / Slug',
                  child: TextFormField(
                    key: const Key('launch_repo_field'),
                    controller: _repoController,
                    decoration: InputDecoration(
                      hintText: '/Users/me/repos/app',
                      suffixIcon: repos.isNotEmpty
                          ? IconButton(
                              tooltip: 'Pick from known repos',
                              onPressed: () => setState(() {
                                _customRepo = false;
                                _repoController.text = repos.first.path;
                              }),
                              icon: const Icon(Icons.list_rounded, size: 18),
                            )
                          : null,
                    ),
                    validator: (v) => (v == null || v.trim().isEmpty)
                        ? 'Repo is required'
                        : null,
                  ),
                ),
              const SizedBox(height: 14),
              Row(
                children: [
                  Expanded(
                    child: LinearLabeledField(
                      label: 'Base Branch',
                      child: TextFormField(
                        controller: _branchController,
                        decoration: const InputDecoration(hintText: 'main'),
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: LinearLabeledField(
                      label: 'Mode',
                      child: DropdownButtonFormField<String>(
                        initialValue: _mode,
                        items: const [
                          DropdownMenuItem(value: 'normal', child: Text('Normal')),
                          DropdownMenuItem(value: 'plan', child: Text('Plan')),
                          DropdownMenuItem(
                            value: 'brainstorm',
                            child: Text('Brainstorm'),
                          ),
                        ],
                        onChanged: (v) {
                          if (v != null) setState(() => _mode = v);
                        },
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Autopilot',
                          style: TextStyle(
                            fontSize: 13.5,
                            fontWeight: FontWeight.w500,
                            color: p.textPrimary,
                          ),
                        ),
                        Text(
                          'Auto-advance safe gates',
                          style: TextStyle(fontSize: 12, color: p.textTertiary),
                        ),
                      ],
                    ),
                  ),
                  Switch(
                    value: _autopilot,
                    onChanged: (v) => setState(() => _autopilot = v),
                  ),
                ],
              ),
              const SizedBox(height: 18),
              LinearButton(
                key: const Key('launch_submit_btn'),
                label: _targetMachineId == '__queue__'
                    ? 'Enqueue Mission'
                    : 'Launch Mission',
                loading: _submitting,
                expand: true,
                onPressed: _submitting ? null : _submit,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
