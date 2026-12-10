import 'package:flutter/material.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../widgets/status_badges.dart';
import 'mission_detail_screen.dart';

/// Filterable Missions & Epics list with Pending Fleet Queue banner and Launch Sheet FAB.
class MissionsScreen extends StatefulWidget {
  const MissionsScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<MissionsScreen> createState() => _MissionsScreenState();
}

class _MissionsScreenState extends State<MissionsScreen> {
  final _searchController = TextEditingController();
  String _query = '';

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

  Future<void> _openLaunchSheet() async {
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
        final machines = store.state.machines;
        final queue = store.state.queue;
        final missions = store.state.missions
            .where(
              (m) => _matchesQuery(m.title, m.ticket, m.repoSlug, m.stage),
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
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          floatingActionButton: FloatingActionButton.extended(
            key: const Key('missions_launch_fab'),
            onPressed: _openLaunchSheet,
            icon: const Icon(Icons.rocket_launch_rounded),
            label: const Text('Launch'),
          ),
          body: RefreshIndicator(
            onRefresh: () => store.refresh(bypassEtag: true),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 96),
              children: [
                // Search Bar
                TextField(
                  key: const Key('missions_search_field'),
                  controller: _searchController,
                  decoration: InputDecoration(
                    hintText: 'Search missions, tickets, repos...',
                    prefixIcon: const Icon(Icons.search),
                    suffixIcon: _query.isNotEmpty
                        ? IconButton(
                            onPressed: () {
                              _searchController.clear();
                              setState(() => _query = '');
                            },
                            icon: const Icon(Icons.clear),
                          )
                        : null,
                  ),
                  onChanged: (v) => setState(() => _query = v.trim()),
                ),
                const SizedBox(height: 10),

                // Machine Filter Chips
                if (machines.isNotEmpty)
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        ChoiceChip(
                          label: const Text('All Macs'),
                          selected: store.machineFilter == null,
                          onSelected: (_) => store.setMachineFilter(null),
                        ),
                        const SizedBox(width: 8),
                        ...machines.map(
                          (m) => Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: ChoiceChip(
                              key: Key('machine_filter_${m.id}'),
                              avatar: Container(
                                width: 8,
                                height: 8,
                                decoration: BoxDecoration(
                                  color: machineStatusColor(m.status),
                                  shape: BoxShape.circle,
                                ),
                              ),
                              label: Text(m.name),
                              selected: store.machineFilter == m.id,
                              onSelected: (_) => store.setMachineFilter(m.id),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),

                // Pending Fleet Queue Banner
                if (queue.isNotEmpty) ...[
                  const SizedBox(height: 14),
                  Card(
                    color: Theme.of(context)
                        .colorScheme
                        .secondaryContainer
                        .withValues(alpha: 0.45),
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              const Icon(Icons.queue_play_next_rounded, size: 18),
                              const SizedBox(width: 8),
                              Text(
                                'Pending Fleet Queue (${queue.length})',
                                style: Theme.of(context)
                                    .textTheme
                                    .titleSmall
                                    ?.copyWith(fontWeight: FontWeight.w700),
                              ),
                            ],
                          ),
                          const SizedBox(height: 8),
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
                                          '${q.repo} · ${q.status}',
                                          style: Theme.of(context)
                                              .textTheme
                                              .bodySmall,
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
                  ),
                ],

                // Epics Section
                if (epics.isNotEmpty) ...[
                  const SizedBox(height: 16),
                  Text(
                    'Epics (${epics.length})',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                  ...epics.map(
                    (e) => Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Card(
                        child: ListTile(
                          leading: const Icon(Icons.layers_outlined),
                          title: Text(e.displayTitle),
                          subtitle: Text(
                            '${e.repoSlug} · ${e.stage ?? 'active'}${e.missionsCount > 0 ? ' · ${e.missionsCount} missions' : ''}',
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

                const SizedBox(height: 16),
                Text(
                  'Missions (${missions.length})',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 8),
                if (missions.isEmpty)
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Text(
                        'No missions match the current filter.',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: Theme.of(context).colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ),
                  )
                else
                  ...missions.map(
                    (m) => Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Card(
                        child: InkWell(
                          key: Key('mission_card_${m.id}'),
                          borderRadius: BorderRadius.circular(14),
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
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Wrap(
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
                                        label: 'Waiting for you',
                                        color: Color(0xFFF59E0B),
                                        icon: Icons.hourglass_top,
                                      ),
                                    if (m.machineName != null)
                                      MachineBadge(
                                        name: m.machineName!,
                                        status: m.machineStatus,
                                      ),
                                    if (m.autopilot)
                                      const StatusPill(
                                        label: 'Autopilot',
                                        color: Color(0xFF10B981),
                                        icon: Icons.bolt,
                                      ),
                                    if (m.prNumber != null)
                                      StatusPill(
                                        label: 'PR #${m.prNumber}',
                                        color: const Color(0xFF6366F1),
                                      ),
                                  ],
                                ),
                                const SizedBox(height: 8),
                                Text(
                                  m.displayTitle,
                                  style: Theme.of(context)
                                      .textTheme
                                      .titleMedium
                                      ?.copyWith(fontWeight: FontWeight.w600),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  '${m.repoSlug} · ${m.ticket ?? m.id}',
                                  style: Theme.of(context)
                                      .textTheme
                                      .bodySmall
                                      ?.copyWith(
                                        color: Theme.of(context)
                                            .colorScheme
                                            .onSurfaceVariant,
                                      ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
              ],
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
      padding: EdgeInsets.fromLTRB(20, 16, 20, bottomInset + 20),
      child: SingleChildScrollView(
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Launch Mission',
                style: Theme.of(context)
                    .textTheme
                    .titleLarge
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 14),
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
              if (repos.isNotEmpty) ...[
                DropdownButtonFormField<String>(
                  key: const Key('launch_repo_dropdown'),
                  initialValue: repos.any((r) => r.path == _repoController.text)
                      ? _repoController.text
                      : null,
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
                const SizedBox(height: 12),
              ],
              TextFormField(
                key: const Key('launch_repo_field'),
                controller: _repoController,
                decoration: const InputDecoration(
                  labelText: 'Repo Path / Slug',
                  hintText: '/Users/me/repos/app',
                ),
                validator: (v) =>
                    (v == null || v.trim().isEmpty) ? 'Repo is required' : null,
              ),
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
