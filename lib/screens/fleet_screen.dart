import 'package:flutter/material.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../widgets/status_badges.dart';

/// Displays connected Macs, Drain/Resume controls, Auto-dispatch scheduler config, and Unpair.
class FleetScreen extends StatelessWidget {
  const FleetScreen({super.key, required this.store});

  final FleetStore store;

  Future<void> _toggleDrain(BuildContext context, MachineInfo machine) async {
    final nextDraining = !machine.isDraining;
    try {
      await store.setMachineDrain(
        machine.id,
        draining: nextDraining,
        checkpoint: nextDraining,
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
                tooltip: 'Toggle Theme',
                onPressed: () {
                  final next = store.themeMode == ThemeMode.dark
                      ? ThemeMode.light
                      : ThemeMode.dark;
                  store.setThemeMode(next);
                },
                icon: Icon(
                  store.themeMode == ThemeMode.dark
                      ? Icons.light_mode_outlined
                      : Icons.dark_mode_outlined,
                ),
              ),
              IconButton(
                tooltip: 'Refresh',
                onPressed: store.loading
                    ? null
                    : () => store.refresh(bypassEtag: true),
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          body: RefreshIndicator(
            onRefresh: () => store.refresh(bypassEtag: true),
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                // Connection & Live Status Card
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Row(
                      children: [
                        Icon(
                          Icons.cloud_done_outlined,
                          color: scheme.primary,
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                store.config?.normalizedHubUrl ?? 'Connected Hub',
                                style: Theme.of(context)
                                    .textTheme
                                    .titleSmall
                                    ?.copyWith(fontWeight: FontWeight.w600),
                                overflow: TextOverflow.ellipsis,
                              ),
                              const SizedBox(height: 4),
                              Wrap(
                                spacing: 8,
                                runSpacing: 4,
                                children: [
                                  StatusPill(
                                    label: store.sseConnected
                                        ? 'Live SSE'
                                        : 'Polling',
                                    color: store.sseConnected
                                        ? const Color(0xFF10B981)
                                        : const Color(0xFFF59E0B),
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
                const SizedBox(height: 16),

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
                                        .titleMedium
                                        ?.copyWith(fontWeight: FontWeight.w600),
                                  ),
                                  Text(
                                    'Automatically assign queued missions to available Macs.',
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
                const SizedBox(height: 18),

                Text(
                  'Connected Macs (${machines.length})',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 10),
                if (machines.isEmpty)
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Text(
                        'No Macs registered with this Fleet Hub yet.',
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                    ),
                  )
                else
                  ...machines.map(
                    (m) => Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Card(
                        child: Padding(
                          padding: const EdgeInsets.all(14),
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
                                          .titleMedium
                                          ?.copyWith(
                                            fontWeight: FontWeight.w600,
                                          ),
                                    ),
                                  ),
                                  StatusPill(
                                    label: m.status,
                                    color: machineStatusColor(m.status),
                                    showDot: true,
                                  ),
                                ],
                              ),
                              const SizedBox(height: 6),
                              Wrap(
                                spacing: 12,
                                runSpacing: 4,
                                children: [
                                  Text(
                                    'Active: ${m.activeMissions}${m.maxMissions != null ? '/${m.maxMissions}' : ''}',
                                    style: Theme.of(context).textTheme.bodySmall,
                                  ),
                                  Text(
                                    'Escalations: ${m.openEscalations}',
                                    style: Theme.of(context).textTheme.bodySmall,
                                  ),
                                  Text(
                                    'Seen: ${formatRelativeAge(m.lastSeenAgeSec)}',
                                    style: Theme.of(context)
                                        .textTheme
                                        .bodySmall
                                        ?.copyWith(
                                          color: scheme.onSurfaceVariant,
                                        ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 10),
                              Row(
                                mainAxisAlignment: MainAxisAlignment.end,
                                children: [
                                  OutlinedButton.icon(
                                    key: Key('fleet_drain_btn_${m.id}'),
                                    onPressed:
                                        (store.actionBusy || m.isOffline)
                                            ? null
                                            : () => _toggleDrain(context, m),
                                    icon: Icon(
                                      m.isDraining
                                          ? Icons.play_arrow_rounded
                                          : Icons.pause_circle_outline,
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
                    ),
                  ),

                const SizedBox(height: 18),
                OutlinedButton.icon(
                  key: const Key('fleet_disconnect_btn'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: scheme.error,
                    side: BorderSide(color: scheme.error.withValues(alpha: 0.6)),
                  ),
                  onPressed: () => _confirmDisconnect(context),
                  icon: const Icon(Icons.logout_rounded),
                  label: const Text('Disconnect / Unpair Device'),
                ),
                const SizedBox(height: 24),
              ],
            ),
          ),
        );
      },
    );
  }
}
