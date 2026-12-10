import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/status_badges.dart';
import 'mission_detail_screen.dart';

enum _MissionStatusFilter { all, active, waiting, done }

/// Filterable Missions & Epics list with Pending Fleet Queue banner,
/// stage progress bars, and streamlined Launch Sheet FAB.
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
    HapticFeedback.lightImpact();
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (ctx) => _LaunchMissionSheet(store: widget.store),
    );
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
        final scheme = Theme.of(context).colorScheme;
        final isDark = Theme.of(context).brightness == Brightness.dark;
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
              IconButton(
                tooltip: 'Refresh',
                onPressed: store.loading
                    ? null
                    : () => store.refresh(bypassEtag: true),
                icon: const Icon(Icons.refresh_rounded),
              ),
            ],
          ),
          floatingActionButton: FloatingActionButton.extended(
            key: const Key('missions_launch_fab'),
            onPressed: _openLaunchSheet,
            icon: const Icon(Icons.rocket_launch_rounded),
            label: const Text('Launch'),
          ),
          body: AdaptivePageBody(
            child: RefreshIndicator(
              onRefresh: () => store.refresh(bypassEtag: true),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 6, 16, 96),
                children: [
                  // Search Bar
                  TextField(
                    key: const Key('missions_search_field'),
                    controller: _searchController,
                    decoration: InputDecoration(
                      hintText: 'Search missions, tickets, repos...',
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: _query.isNotEmpty
                          ? IconButton(
                              onPressed: () {
                                _searchController.clear();
                                setState(() => _query = '');
                              },
                              icon: const Icon(Icons.clear_rounded),
                            )
                          : null,
                    ),
                    onChanged: (v) => setState(() => _query = v.trim()),
                  ),
                  const SizedBox(height: 10),

                  // Status & Machine Filters
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        ..._MissionStatusFilter.values.map((f) {
                          final label = switch (f) {
                            _MissionStatusFilter.all => 'All',
                            _MissionStatusFilter.active => 'Active',
                            _MissionStatusFilter.waiting => 'Waiting',
                            _MissionStatusFilter.done => 'Done',
                          };
                          return Padding(
                            padding: const EdgeInsets.only(right: 6),
                            child: ChoiceChip(
                              label: Text(label),
                              selected: _statusFilter == f,
                              onSelected: (_) {
                                HapticFeedback.selectionClick();
                                setState(() => _statusFilter = f);
                              },
                            ),
                          );
                        }),
                        if (machines.isNotEmpty) ...[
                          Container(
                            height: 20,
                            width: 1,
                            margin: const EdgeInsets.symmetric(horizontal: 6),
                            color: scheme.outlineVariant,
                          ),
                          ChoiceChip(
                            label: const Text('All Macs'),
                            selected: store.machineFilter == null,
                            onSelected: (_) {
                              HapticFeedback.selectionClick();
                              store.setMachineFilter(null);
                            },
                          ),
                          const SizedBox(width: 6),
                          ...machines.map(
                            (m) => Padding(
                              padding: const EdgeInsets.only(right: 6),
                              child: ChoiceChip(
                                key: Key('machine_filter_${m.id}'),
                                avatar: Container(
                                  width: 7,
                                  height: 7,
                                  decoration: BoxDecoration(
                                    color: machineStatusColor(m.status),
                                    shape: BoxShape.circle,
                                  ),
                                ),
                                label: Text(m.name),
                                selected: store.machineFilter == m.id,
                                onSelected: (_) {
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

                  // Pending Fleet Queue Banner
                  if (queue.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: scheme.primary.withValues(
                          alpha: isDark ? 0.14 : 0.07,
                        ),
                        borderRadius: BorderRadius.circular(FleetTheme.cardRadius),
                        border: Border.all(
                          color: scheme.primary.withValues(
                            alpha: isDark ? 0.34 : 0.22,
                          ),
                        ),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Icon(
                                Icons.queue_play_next_rounded,
                                size: 18,
                                color: scheme.primary,
                              ),
                              const SizedBox(width: 8),
                              Text(
                                'Pending Fleet Queue (${queue.length})',
                                style: Theme.of(context)
                                    .textTheme
                                    .titleSmall
                                    ?.copyWith(color: scheme.primary),
                              ),
                            ],
                          ),
                          const SizedBox(height: 10),
                          ...queue.map(
                            (q) => Padding(
                              padding: const EdgeInsets.only(top: 6),
                              child: Row(
                                children: [
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          q.displayLabel,
                                          style: Theme.of(context)
                                              .textTheme
                                              .bodyMedium
                                              ?.copyWith(
                                                fontWeight: FontWeight.w600,
                                              ),
                                        ),
                                        Text(
                                          '${q.repo.split('/').last} · ${q.mode} · ${q.status}',
                                          style: Theme.of(context)
                                              .textTheme
                                              .bodySmall
                                              ?.copyWith(
                                                color: scheme.onSurfaceVariant,
                                              ),
                                        ),
                                      ],
                                    ),
                                  ),
                                  TextButton(
                                    key: Key('queue_assign_${q.id}'),
                                    onPressed: store.actionBusy
                                        ? null
                                        : () => _assignQueueItem(q),
                                    child: const Text('Assign'),
                                  ),
                                  TextButton(
                                    key: Key('queue_cancel_${q.id}'),
                                    onPressed: store.actionBusy
                                        ? null
                                        : () => _cancelQueueItem(q),
                                    child: const Text('Cancel'),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],

                  // Epics Section
                  if (epics.isNotEmpty) ...[
                    const SizedBox(height: 20),
                    Text(
                      'Epics (${epics.length})',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    ...epics.map(
                      (e) => Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: Card(
                          child: ListTile(
                            leading: Container(
                              width: 36,
                              height: 36,
                              decoration: BoxDecoration(
                                color: scheme.primary.withValues(alpha: 0.12),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: Icon(
                                Icons.layers_outlined,
                                size: 20,
                                color: scheme.primary,
                              ),
                            ),
                            title: Text(
                              e.displayTitle,
                              style: Theme.of(context).textTheme.titleSmall,
                            ),
                            subtitle: Text(
                              '${e.repoSlug} · ${e.stage ?? 'active'}${e.missionsCount > 0 ? ' · ${e.missionsCount} missions' : ''}',
                              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                color: scheme.onSurfaceVariant,
                              ),
                            ),
                            trailing: e.machineName != null
                                ? MachineBadge(
                                    name: e.machineName!,
                                    status: e.machineStatus,
                                  )
                                : null,
                          ),
                        ),
                      ),
                    ),
                  ],

                  const SizedBox(height: 20),
                  Text(
                    'Missions (${missions.length})',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  if (missions.isEmpty)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          children: [
                            Icon(
                              Icons.rocket_launch_outlined,
                              size: 32,
                              color: scheme.onSurfaceVariant,
                            ),
                            const SizedBox(height: 10),
                            Text(
                              'No missions match this filter',
                              style: Theme.of(context).textTheme.titleSmall,
                            ),
                            const SizedBox(height: 4),
                            Text(
                              'Try clearing your search or launch a new mission with the button below.',
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                color: scheme.onSurfaceVariant,
                              ),
                            ),
                          ],
                        ),
                      ),
                    )
                  else
                    ...missions.map(
                      (m) {
                        final updatedAge = formatIsoAge(m.updated);
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 10),
                          child: Card(
                            child: InkWell(
                              key: Key('mission_card_${m.id}'),
                              borderRadius:
                                  BorderRadius.circular(FleetTheme.cardRadius),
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
                                padding: const EdgeInsets.all(15),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        Expanded(
                                          child: Wrap(
                                            spacing: 6,
                                            runSpacing: 6,
                                            children: [
                                              StatusPill(
                                                label: m.stage ?? 'unknown',
                                                color: stageStatusColor(
                                                  m.stage,
                                                  m.status,
                                                  waiting: m.waiting,
                                                ),
                                              ),
                                              if (m.waiting)
                                                const StatusPill(
                                                  label: 'Waiting',
                                                  color: FleetColors.amber,
                                                  icon: Icons.hourglass_top_rounded,
                                                ),
                                              if (m.machineName != null)
                                                MachineBadge(
                                                  name: m.machineName!,
                                                  status: m.machineStatus,
                                                ),
                                              if (m.autopilot)
                                                const StatusPill(
                                                  label: 'Autopilot',
                                                  color: FleetColors.emerald,
                                                  icon: Icons.bolt_rounded,
                                                ),
                                              if (m.prNumber != null)
                                                StatusPill(
                                                  label: 'PR #${m.prNumber}',
                                                  color: scheme.primary,
                                                ),
                                            ],
                                          ),
                                        ),
                                        if (updatedAge != null) ...[
                                          const SizedBox(width: 8),
                                          Text(
                                            updatedAge,
                                            style: Theme.of(context)
                                                .textTheme
                                                .bodySmall
                                                ?.copyWith(
                                                  color: scheme.onSurfaceVariant,
                                                ),
                                          ),
                                        ],
                                      ],
                                    ),
                                    const SizedBox(height: 10),
                                    Text(
                                      m.displayTitle,
                                      style:
                                          Theme.of(context).textTheme.titleMedium,
                                    ),
                                    const SizedBox(height: 4),
                                    Text(
                                      '${m.repoSlug} · ${m.ticket ?? m.id}',
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(
                                            color: scheme.onSurfaceVariant,
                                            fontFamily: 'monospace',
                                          ),
                                    ),
                                    if (m.stagesOrder.isNotEmpty) ...[
                                      const SizedBox(height: 12),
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
                            ),
                          ),
                        );
                      },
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

class _LaunchMissionSheet extends StatefulWidget {
  const _LaunchMissionSheet({required this.store});

  final FleetStore store;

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
    final onlineMachines = widget.store.state.machines
        .where((m) => m.isOnline)
        .toList(growable: false);
    final repos = widget.store.repos;
    final bottomInset = MediaQuery.of(context).viewInsets.bottom;

    return Padding(
      padding: EdgeInsets.fromLTRB(20, 4, 20, bottomInset + 20),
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
              const SizedBox(height: 16),
              DropdownButtonFormField<String>(
                key: const Key('launch_target_dropdown'),
                initialValue: _targetMachineId,
                decoration: const InputDecoration(
                  labelText: 'Target Mac or Fleet Queue',
                ),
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
              const SizedBox(height: 12),
              TextFormField(
                key: const Key('launch_ticket_field'),
                controller: _ticketController,
                textInputAction: TextInputAction.next,
                decoration: const InputDecoration(
                  labelText: 'Ticket (optional)',
                  hintText: 'WBS-15469',
                ),
              ),
              const SizedBox(height: 12),
              TextFormField(
                key: const Key('launch_prompt_field'),
                controller: _promptController,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Prompt (optional if Ticket provided)',
                  hintText: 'Describe the mission objective...',
                ),
              ),
              const SizedBox(height: 12),
              if (repos.isNotEmpty && !_customRepo) ...[
                Row(
                  children: [
                    Expanded(
                      child: DropdownButtonFormField<String>(
                        key: const Key('launch_repo_dropdown'),
                        initialValue: repos.any((r) => r.path == _repoController.text)
                            ? _repoController.text
                            : repos.first.path,
                        decoration: const InputDecoration(
                          labelText: 'Repository',
                        ),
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
                      icon: const Icon(Icons.edit_outlined),
                    ),
                  ],
                ),
              ] else ...[
                TextFormField(
                  key: const Key('launch_repo_field'),
                  controller: _repoController,
                  decoration: InputDecoration(
                    labelText: 'Repo Path / Slug',
                    hintText: '/Users/me/repos/app',
                    suffixIcon: repos.isNotEmpty
                        ? IconButton(
                            tooltip: 'Pick from known repos',
                            onPressed: () => setState(() {
                              _customRepo = false;
                              _repoController.text = repos.first.path;
                            }),
                            icon: const Icon(Icons.list_rounded),
                          )
                        : null,
                  ),
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Repo is required' : null,
                ),
              ],
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: TextFormField(
                      controller: _branchController,
                      decoration: const InputDecoration(
                        labelText: 'Base Branch',
                        hintText: 'main',
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: _mode,
                      decoration: const InputDecoration(labelText: 'Mode'),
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
                ],
              ),
              const SizedBox(height: 8),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Autopilot'),
                subtitle: const Text('Auto-advance safe gates'),
                value: _autopilot,
                onChanged: (v) => setState(() => _autopilot = v),
              ),
              const SizedBox(height: 12),
              FilledButton.icon(
                key: const Key('launch_submit_btn'),
                onPressed: _submitting ? null : _submit,
                icon: _submitting
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.rocket_launch_rounded),
                label: Text(
                  _targetMachineId == '__queue__'
                      ? 'Enqueue Mission'
                      : 'Launch Mission',
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
