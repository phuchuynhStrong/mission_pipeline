import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/compact_rows.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'epic_detail_screen.dart';
import 'mission_detail_screen.dart';

enum _MissionStatusFilter { active, waiting, awaiting, epics, all, done }

/// Compact, Active-first Missions & Queue browser — collapsible search,
/// urgency-grouped 2-line mission rows with inline Answer chips, and
/// responsive layout across phones, tablets, and desktops.
class MissionsScreen extends StatefulWidget {
  const MissionsScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<MissionsScreen> createState() => _MissionsScreenState();
}

class _MissionsScreenState extends State<MissionsScreen> {
  final _searchController = TextEditingController();
  String _query = '';
  bool _searchVisible = false;
  _MissionStatusFilter _statusFilter = _MissionStatusFilter.active;

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  void _toggleSearch() {
    HapticFeedback.selectionClick();
    setState(() {
      _searchVisible = !_searchVisible;
      if (!_searchVisible) {
        _searchController.clear();
        _query = '';
      }
    });
  }

  bool _matchesQuery(String? a, String? b, String? c, String? d) {
    if (_query.isEmpty) return true;
    final q = _query.toLowerCase();
    return (a?.toLowerCase().contains(q) ?? false) ||
        (b?.toLowerCase().contains(q) ?? false) ||
        (c?.toLowerCase().contains(q) ?? false) ||
        (d?.toLowerCase().contains(q) ?? false);
  }

  bool _matchesStatus(FleetState state, MissionSummary m) {
    switch (_statusFilter) {
      case _MissionStatusFilter.all:
        return true;
      case _MissionStatusFilter.active:
        return !m.terminal;
      case _MissionStatusFilter.waiting:
        return m.waiting;
      case _MissionStatusFilter.awaiting:
        return resolveAwaitingCommand(state, m) != null;
      case _MissionStatusFilter.done:
        return m.terminal;
      case _MissionStatusFilter.epics:
        return false;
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
        final allMissions = store.state.missions;

        final activeCount = allMissions.where((m) => !m.terminal).length;
        final waitingCount = allMissions.where((m) => m.waiting).length;
        final awaitingCount = allMissions
            .where((m) => resolveAwaitingCommand(store.state, m) != null)
            .length;
        final doneCount = allMissions.where((m) => m.terminal).length;

        final missions = allMissions
            .where(
              (m) =>
                  _matchesStatus(store.state, m) &&
                  _matchesQuery(m.title, m.ticket, m.repoSlug, m.stage),
            )
            .toList(growable: false);

        final awaitingCommandMissions = missions
            .where((m) => resolveAwaitingCommand(store.state, m) != null)
            .toList(growable: false);
        final awaitingSet = awaitingCommandMissions
            .map((m) => '${m.repoSlug}/${m.id}')
            .toSet();
        final waitingMissions = missions
            .where((m) =>
                m.waiting && !awaitingSet.contains('${m.repoSlug}/${m.id}'))
            .toList(growable: false);
        final runningMissions = missions
            .where((m) =>
                !m.waiting &&
                !m.terminal &&
                !awaitingSet.contains('${m.repoSlug}/${m.id}'))
            .toList(growable: false);
        final completedMissions = missions
            .where((m) => m.terminal && !m.waiting)
            .toList(growable: false);

        final allEpics = store.state.epics;
        final epics = allEpics
            .where(
              (e) => _matchesQuery(
                e.title,
                e.ticket,
                e.repoSlug,
                e.status ?? e.stage,
              ),
            )
            .toList(growable: false);

        void openMission(MissionSummary m) {
          Navigator.of(context).push(
            MaterialPageRoute<void>(
              builder: (_) => MissionDetailScreen(store: store, summary: m),
            ),
          );
        }

        void openEpic(EpicSummary e) {
          Navigator.of(context).push(
            MaterialPageRoute<void>(
              builder: (_) => EpicDetailScreen(store: store, summary: e),
            ),
          );
        }

        Widget buildMissionGroup(
          String title,
          List<MissionSummary> list,
          bool wide,
        ) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: 18),
              LinearSectionHeader(title: title, count: list.length),
              LinearGroup(
                children: list.map((m) {
                  final esc = findOpenEscalationForMission(store.state, m);
                  final cmd = resolveAwaitingCommand(store.state, m);
                  return CompactMissionRow(
                    mission: m,
                    wide: wide,
                    awaitingCommand: cmd,
                    onTap: () => openMission(m),
                    onAnswer: esc != null
                        ? () => showQuickEscalationSheet(context, store, esc)
                        : null,
                    onMerge: cmd != null && cmd.canMerge && !store.actionBusy
                        ? () => showMergeMissionDialog(context, store, m)
                        : null,
                  );
                }).toList(growable: false),
              ),
            ],
          );
        }

        return Scaffold(
          appBar: AppBar(
            title: const Text('Missions'),
            actions: [
              IconButton(
                key: const Key('missions_search_toggle'),
                tooltip: _searchVisible ? 'Hide search' : 'Search missions',
                onPressed: _toggleSearch,
                icon: Icon(
                  _searchVisible ? Icons.search_off_rounded : Icons.search_rounded,
                  size: 19,
                ),
              ),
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
          body: LayoutBuilder(
            builder: (context, constraints) {
              final wide = constraints.maxWidth >= FleetTheme.railBreakpoint;
              final hPad =
                  FleetTheme.pageHorizontalPadding(constraints.maxWidth);

              return AdaptivePageBody(
                maxWidth: wide
                    ? FleetTheme.mediumContentWidth
                    : FleetTheme.maxContentWidth,
                child: RefreshIndicator(
                  onRefresh: () => store.refresh(bypassEtag: true),
                  child: ListView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: EdgeInsets.fromLTRB(hPad, 4, hPad, 36),
                    children: [
                      // Collapsible recessed search input
                      AnimatedSize(
                        duration: const Duration(milliseconds: 160),
                        curve: Curves.easeOutCubic,
                        child: _searchVisible
                            ? Padding(
                                padding: const EdgeInsets.only(bottom: 10),
                                child: TextField(
                                  key: const Key('missions_search_field'),
                                  controller: _searchController,
                                  autofocus: true,
                                  style: TextStyle(
                                    fontSize: 13.5,
                                    color: p.textPrimary,
                                  ),
                                  decoration: InputDecoration(
                                    hintText:
                                        'Filter missions, tickets, repos...',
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
                                  onChanged: (v) =>
                                      setState(() => _query = v.trim()),
                                ),
                              )
                            : const SizedBox.shrink(),
                      ),

                      // Compact status tabs with live counts + Mac filter
                      SingleChildScrollView(
                        scrollDirection: Axis.horizontal,
                        child: Row(
                          children: [
                            ..._MissionStatusFilter.values.map((f) {
                              final selected = _statusFilter == f;
                              final label = switch (f) {
                                _MissionStatusFilter.active =>
                                  'Active ($activeCount)',
                                _MissionStatusFilter.waiting =>
                                  'Waiting ($waitingCount)',
                                _MissionStatusFilter.awaiting =>
                                  'Awaiting ($awaitingCount)',
                                _MissionStatusFilter.epics =>
                                  'Epics (${allEpics.length})',
                                _MissionStatusFilter.all =>
                                  'All (${allMissions.length})',
                                _MissionStatusFilter.done =>
                                  'Done ($doneCount)',
                              };
                              return Padding(
                                padding: const EdgeInsets.only(right: 4),
                                child: _QuietFilterTab(
                                  label: label,
                                  dotColor: f == _MissionStatusFilter.waiting &&
                                          waitingCount > 0
                                      ? p.signalAmber
                                      : f == _MissionStatusFilter.awaiting &&
                                              awaitingCount > 0
                                          ? p.signalGreen
                                          : null,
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
                                margin:
                                    const EdgeInsets.symmetric(horizontal: 10),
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
                        const SizedBox(height: 18),
                        LinearSectionHeader(
                          title: 'Pending Fleet Queue',
                          count: queue.length,
                        ),
                        LinearGroup(
                          children: queue.map((q) {
                            return Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 13,
                                vertical: 9,
                              ),
                              child: Row(
                                children: [
                                  StatusDot(color: p.signalAmber, size: 7),
                                  const SizedBox(width: 10),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          q.displayLabel,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 13.5,
                                            fontWeight: FontWeight.w500,
                                            color: p.textPrimary,
                                          ),
                                        ),
                                        const SizedBox(height: 1),
                                        Text(
                                          '${q.repo.split('/').last} · ${q.mode} · ${q.status}',
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 11.5,
                                            color: p.textTertiary,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                  const SizedBox(width: 8),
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

                      // Missions — grouped by urgency (hidden on Epics-only tab)
                      if (_statusFilter == _MissionStatusFilter.epics) ...[
                        if (epics.isEmpty) ...[
                          const SizedBox(height: 18),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 18,
                              vertical: 24,
                            ),
                            decoration: BoxDecoration(
                              color: p.surface,
                              borderRadius:
                                  BorderRadius.circular(FleetTheme.radiusMd),
                              border: Border.all(color: p.border),
                            ),
                            child: Column(
                              children: [
                                Text(
                                  'No epics match this filter',
                                  style: TextStyle(
                                    fontSize: 13.5,
                                    fontWeight: FontWeight.w500,
                                    color: p.textPrimary,
                                  ),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  'Clear your search or launch a new epic.',
                                  textAlign: TextAlign.center,
                                  style: TextStyle(
                                    fontSize: 12,
                                    color: p.textTertiary,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ] else ...[
                          const SizedBox(height: 18),
                          LinearSectionHeader(
                            title: 'Epics',
                            count: epics.length,
                          ),
                          LinearGroup(
                            children: epics
                                .map(
                                  (e) => CompactEpicRow(
                                    epic: e,
                                    wide: wide,
                                    onTap: () => openEpic(e),
                                  ),
                                )
                                .toList(growable: false),
                          ),
                        ],
                      ] else ...[
                        if (missions.isEmpty) ...[
                          const SizedBox(height: 18),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 18,
                              vertical: 24,
                            ),
                            decoration: BoxDecoration(
                              color: p.surface,
                              borderRadius:
                                  BorderRadius.circular(FleetTheme.radiusMd),
                              border: Border.all(color: p.border),
                            ),
                            child: Column(
                              children: [
                                Text(
                                  _statusFilter == _MissionStatusFilter.active
                                      ? 'No active missions'
                                      : 'No missions match this filter',
                                  style: TextStyle(
                                    fontSize: 13.5,
                                    fontWeight: FontWeight.w500,
                                    color: p.textPrimary,
                                  ),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  _statusFilter ==
                                              _MissionStatusFilter.active &&
                                          doneCount > 0
                                      ? 'Switch to All or Done to inspect $doneCount completed runs.'
                                      : 'Clear your search or launch a new mission.',
                                  textAlign: TextAlign.center,
                                  style: TextStyle(
                                    fontSize: 12,
                                    color: p.textTertiary,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ] else ...[
                          if (waitingMissions.isNotEmpty)
                            buildMissionGroup(
                              'Waiting for you',
                              waitingMissions,
                              wide,
                            ),
                          if (awaitingCommandMissions.isNotEmpty)
                            buildMissionGroup(
                              'Awaiting Command',
                              awaitingCommandMissions,
                              wide,
                            ),
                          if (runningMissions.isNotEmpty)
                            buildMissionGroup('Running', runningMissions, wide),
                          if (completedMissions.isNotEmpty)
                            buildMissionGroup(
                              'Completed',
                              completedMissions,
                              wide,
                            ),
                        ],

                        // Epics
                        if (epics.isNotEmpty) ...[
                          const SizedBox(height: 20),
                          LinearSectionHeader(
                            title: 'Epics',
                            count: epics.length,
                          ),
                          LinearGroup(
                            children: epics
                                .map(
                                  (e) => CompactEpicRow(
                                    epic: e,
                                    wide: wide,
                                    onTap: () => openEpic(e),
                                  ),
                                )
                                .toList(growable: false),
                          ),
                        ],
                      ],
                    ],
                  ),
                ),
              );
            },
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
  final _groupNameController = TextEditingController();
  final _promptController = TextEditingController();
  final _repoController = TextEditingController();
  final _branchController = TextEditingController();

  bool get _isMultiTicket =>
      _ticketController.text
          .trim()
          .split(RegExp(r'[\s,]+'))
          .where((s) => s.isNotEmpty)
          .length >=
      2;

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
    _groupNameController.dispose();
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
        groupName: _isMultiTicket ? _groupNameController.text.trim() : '',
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
                label: 'Ticket(s)',
                child: TextFormField(
                  key: const Key('launch_ticket_field'),
                  controller: _ticketController,
                  textInputAction: TextInputAction.next,
                  onChanged: (_) => setState(() {}),
                  decoration: const InputDecoration(
                    hintText: 'WBS-15469 or WBS-101, WBS-102',
                  ),
                ),
              ),
              if (_isMultiTicket) ...[
                const SizedBox(height: 14),
                LinearLabeledField(
                  label: 'Group name (optional)',
                  child: TextFormField(
                    key: const Key('launch_group_name_field'),
                    controller: _groupNameController,
                    textInputAction: TextInputAction.next,
                    decoration: const InputDecoration(
                      hintText: 'job-detail-fixes',
                    ),
                  ),
                ),
              ],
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
