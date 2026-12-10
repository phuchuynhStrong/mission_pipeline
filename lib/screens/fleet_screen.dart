import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/status_badges.dart';

/// Displays connected Macs with capacity bars, Drain/Resume controls,
/// Auto-dispatch scheduler config, 3-way theme selector, and Disconnect/Unpair.
class FleetScreen extends StatelessWidget {
  const FleetScreen({super.key, required this.store});

  final FleetStore store;

  Future<void> _toggleDrain(BuildContext context, MachineInfo machine) async {
    final nextDraining = !machine.isDraining;
    bool checkpoint = nextDraining;

    if (nextDraining && machine.activeMissions > 0) {
      final result = await showDialog<({bool confirmed, bool checkpoint})>(
        context: context,
        builder: (ctx) {
          var cp = true;
          return StatefulBuilder(
            builder: (ctx, setDialogState) => AlertDialog(
              title: Text('Drain ${machine.name}?'),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Stop scheduling new missions on ${machine.name} (${machine.activeMissions} active).',
                  ),
                  const SizedBox(height: 10),
                  CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Checkpoint active missions'),
                    value: cp,
                    onChanged: (v) => setDialogState(() => cp = v ?? true),
                  ),
                ],
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(ctx),
                  child: const Text('Cancel'),
                ),
                FilledButton(
                  key: const Key('fleet_drain_confirm_btn'),
                  onPressed: () =>
                      Navigator.pop(ctx, (confirmed: true, checkpoint: cp)),
                  child: const Text('Drain Mac'),
                ),
              ],
            ),
          );
        },
      );
      if (result == null || !result.confirmed) return;
      checkpoint = result.checkpoint;
    }

    HapticFeedback.mediumImpact();
    try {
      await store.setMachineDrain(
        machine.id,
        draining: nextDraining,
        checkpoint: checkpoint,
      );
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              nextDraining
                  ? 'Draining ${machine.name}...'
                  : 'Resumed ${machine.name}',
            ),
          ),
        );
      }
    } catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Drain toggle failed: $e')),
        );
      }
    }
  }

  Future<void> _updateScheduler(
    BuildContext context, {
    bool? enabled,
    String? policy,
  }) async {
    HapticFeedback.selectionClick();
    try {
      await store.updateScheduler(enabled: enabled, policy: policy);
    } catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Scheduler update failed: $e')),
        );
      }
    }
  }

  Future<void> _confirmDisconnect(BuildContext context) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Disconnect from Fleet Hub?'),
        content: const Text(
          'This removes the saved Hub credentials from this device. You can pair again anytime.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Disconnect'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      HapticFeedback.mediumImpact();
      await store.disconnect();
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: store,
      builder: (context, _) {
        final machines = store.state.machines;
        final scheduler = store.state.scheduler;
        final coord = store.state.coordinator;
        final scheme = Theme.of(context).colorScheme;

        return Scaffold(
          appBar: AppBar(
            title: const Text('Fleet'),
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
          body: AdaptivePageBody(
            child: RefreshIndicator(
              onRefresh: () => store.refresh(bypassEtag: true),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
                children: [
                  // Hub Connection Card
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Row(
                        children: [
                          Container(
                            width: 40,
                            height: 40,
                            decoration: BoxDecoration(
                              color: scheme.primary.withValues(alpha: 0.12),
                              borderRadius: BorderRadius.circular(11),
                            ),
                            child: Icon(
                              Icons.cloud_done_outlined,
                              color: scheme.primary,
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  store.config?.normalizedHubUrl ??
                                      'Connected Hub',
                                  style: Theme.of(context).textTheme.titleSmall,
                                  overflow: TextOverflow.ellipsis,
                                ),
                                const SizedBox(height: 6),
                                Wrap(
                                  spacing: 8,
                                  runSpacing: 4,
                                  children: [
                                    StatusPill(
                                      label: store.sseConnected
                                          ? 'Live SSE'
                                          : 'Polling',
                                      color: store.sseConnected
                                          ? FleetColors.emerald
                                          : FleetColors.amber,
                                      showDot: true,
                                    ),
                                    StatusPill(
                                      label:
                                          '${coord.onlineMachines}/${coord.totalMachines} Macs online',
                                      color: scheme.primary,
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),

                  const SizedBox(height: 18),
                  Text(
                    'Connected Macs (${machines.length})',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  if (machines.isEmpty)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(20),
                        child: Text(
                          'No Macs registered with this Fleet Hub yet.',
                          style: Theme.of(context)
                              .textTheme
                              .bodyMedium
                              ?.copyWith(color: scheme.onSurfaceVariant),
                        ),
                      ),
                    )
                  else
                    ...machines.map(
                      (m) {
                        final maxM = m.maxMissions ?? 3;
                        final ratio = maxM > 0
                            ? (m.activeMissions / maxM).clamp(0.0, 1.0)
                            : 0.0;
                        final loadColor = ratio >= 1.0
                            ? FleetColors.amber
                            : scheme.primary;
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 10),
                          child: Card(
                            child: Padding(
                              padding: const EdgeInsets.all(15),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Expanded(
                                        child: Text(
                                          m.name,
                                          style: Theme.of(context)
                                              .textTheme
                                              .titleMedium,
                                        ),
                                      ),
                                      StatusPill(
                                        label: m.status,
                                        color: machineStatusColor(m.status),
                                        showDot: true,
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 10),
                                  // Capacity load bar
                                  Row(
                                    children: [
                                      Expanded(
                                        child: ClipRRect(
                                          borderRadius:
                                              BorderRadius.circular(999),
                                          child: LinearProgressIndicator(
                                            value: ratio,
                                            minHeight: 6,
                                            backgroundColor:
                                                scheme.surfaceContainerHighest,
                                            valueColor: AlwaysStoppedAnimation(
                                              m.isOffline
                                                  ? FleetColors.slateMuted
                                                  : loadColor,
                                            ),
                                          ),
                                        ),
                                      ),
                                      const SizedBox(width: 12),
                                      Text(
                                        '${m.activeMissions}/$maxM slots',
                                        style: Theme.of(context)
                                            .textTheme
                                            .labelMedium,
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 10),
                                  Row(
                                    children: [
                                      Expanded(
                                        child: Wrap(
                                          spacing: 12,
                                          runSpacing: 4,
                                          children: [
                                            Text(
                                              'Escalations: ${m.openEscalations}',
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .bodySmall
                                                  ?.copyWith(
                                                    color:
                                                        scheme.onSurfaceVariant,
                                                  ),
                                            ),
                                            Text(
                                              'Seen ${formatRelativeAge(m.lastSeenAgeSec)}',
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .bodySmall
                                                  ?.copyWith(
                                                    color:
                                                        scheme.onSurfaceVariant,
                                                  ),
                                            ),
                                          ],
                                        ),
                                      ),
                                      OutlinedButton.icon(
                                        key: Key('fleet_drain_btn_${m.id}'),
                                        onPressed:
                                            (store.actionBusy || m.isOffline)
                                                ? null
                                                : () => _toggleDrain(context, m),
                                        icon: Icon(
                                          m.isDraining
                                              ? Icons.play_arrow_rounded
                                              : Icons.pause_circle_outline_rounded,
                                          size: 18,
                                        ),
                                        label: Text(
                                          m.isDraining ? 'Resume' : 'Drain',
                                        ),
                                      ),
                                    ],
                                  ),
                                ],
                              ),
                            ),
                          ),
                        );
                      },
                    ),

                  const SizedBox(height: 18),
                  Text(
                    'Scheduler & Appearance',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),

                  // Auto-Dispatch Scheduler Card
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      'Auto-Dispatch Scheduler',
                                      style: Theme.of(context)
                                          .textTheme
                                          .titleSmall,
                                    ),
                                    const SizedBox(height: 2),
                                    Text(
                                      'Assign queued missions automatically when slots free up.',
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
                              Switch(
                                key: const Key('fleet_autodispatch_switch'),
                                value: scheduler.enabled,
                                onChanged: store.actionBusy
                                    ? null
                                    : (val) =>
                                        _updateScheduler(context, enabled: val),
                              ),
                            ],
                          ),
                          const SizedBox(height: 12),
                          DropdownButtonFormField<String>(
                            key: const Key('fleet_policy_dropdown'),
                            initialValue: scheduler.policy,
                            decoration: const InputDecoration(
                              labelText: 'Dispatch Policy',
                            ),
                            items: const [
                              DropdownMenuItem(
                                value: 'least_loaded',
                                child: Text('Least Loaded'),
                              ),
                              DropdownMenuItem(
                                value: 'round_robin',
                                child: Text('Round Robin'),
                              ),
                              DropdownMenuItem(
                                value: 'prefer_machine',
                                child: Text('Prefer Machine'),
                              ),
                            ],
                            onChanged: store.actionBusy
                                ? null
                                : (val) {
                                    if (val != null) {
                                      _updateScheduler(context, policy: val);
                                    }
                                  },
                          ),
                        ],
                      ),
                    ),
                  ),

                  const SizedBox(height: 12),

                  // 3-Way Appearance Card
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Appearance',
                            style: Theme.of(context).textTheme.titleSmall,
                          ),
                          const SizedBox(height: 10),
                          SizedBox(
                            width: double.infinity,
                            child: SegmentedButton<ThemeMode>(
                              segments: const [
                                ButtonSegment(
                                  value: ThemeMode.system,
                                  label: Text('System'),
                                  icon: Icon(Icons.brightness_auto_outlined, size: 16),
                                ),
                                ButtonSegment(
                                  value: ThemeMode.light,
                                  label: Text('Light'),
                                  icon: Icon(Icons.light_mode_outlined, size: 16),
                                ),
                                ButtonSegment(
                                  value: ThemeMode.dark,
                                  label: Text('Dark'),
                                  icon: Icon(Icons.dark_mode_outlined, size: 16),
                                ),
                              ],
                              selected: {store.themeMode},
                              onSelectionChanged: (next) {
                                HapticFeedback.selectionClick();
                                store.setThemeMode(next.first);
                              },
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),

                  const SizedBox(height: 20),
                  OutlinedButton.icon(
                    key: const Key('fleet_disconnect_btn'),
                    style: OutlinedButton.styleFrom(
                      foregroundColor: scheme.error,
                      side: BorderSide(color: scheme.error.withValues(alpha: 0.5)),
                    ),
                    onPressed: () => _confirmDisconnect(context),
                    icon: const Icon(Icons.logout_rounded),
                    label: const Text('Disconnect / Unpair Device'),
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
