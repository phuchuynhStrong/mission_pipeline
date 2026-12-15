import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../build_info.dart';
import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';

/// Linear-style Fleet management screen — hairline-grouped Macs with crisp
/// 3px capacity meters, Drain confirmation, Scheduler settings, and Appearance.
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
                LinearButton(
                  label: 'Cancel',
                  variant: LinearButtonVariant.ghost,
                  compact: true,
                  onPressed: () => Navigator.pop(ctx),
                ),
                LinearButton(
                  key: const Key('fleet_drain_confirm_btn'),
                  label: 'Drain Mac',
                  compact: true,
                  onPressed: () =>
                      Navigator.pop(ctx, (confirmed: true, checkpoint: cp)),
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
          'Removes saved Hub credentials from this device. You can pair again anytime.',
        ),
        actions: [
          LinearButton(
            label: 'Cancel',
            variant: LinearButtonVariant.ghost,
            compact: true,
            onPressed: () => Navigator.pop(ctx, false),
          ),
          LinearButton(
            label: 'Disconnect',
            variant: LinearButtonVariant.destructive,
            compact: true,
            onPressed: () => Navigator.pop(ctx, true),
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
        final p = FleetPalette.of(context);
        final machines = store.state.machines;
        final scheduler = store.state.scheduler;
        final coord = store.state.coordinator;

        return Scaffold(
          appBar: AppBar(
            title: const Text('Fleet'),
            actions: [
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
                padding: const EdgeInsets.fromLTRB(20, 6, 20, 40),
                children: [
                  // Minimal Hub status strip
                  Row(
                    children: [
                      StatusDot(
                        color:
                            store.sseConnected ? p.signalGreen : p.signalAmber,
                        size: 7,
                        glow: store.sseConnected,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          store.config?.normalizedHubUrl ?? 'Connected Hub',
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 13,
                            fontFamily: 'monospace',
                            color: p.textSecondary,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        '${coord.onlineMachines}/${coord.totalMachines} online',
                        style: TextStyle(
                          fontSize: 12.5,
                          color: p.textTertiary,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ],
                  ),

                  const SizedBox(height: 22),
                  LinearSectionHeader(
                    title: 'Machines',
                    count: machines.length,
                  ),
                  if (machines.isEmpty)
                    Container(
                      padding: const EdgeInsets.all(20),
                      decoration: BoxDecoration(
                        color: p.surface,
                        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                        border: Border.all(color: p.border),
                      ),
                      child: Text(
                        'No Macs registered with this Fleet Hub yet.',
                        style: TextStyle(fontSize: 13, color: p.textTertiary),
                      ),
                    )
                  else
                    LinearGroup(
                      children: machines.map((m) {
                        final maxM = m.maxMissions ?? 3;
                        final ratio = maxM > 0
                            ? (m.activeMissions / maxM).clamp(0.0, 1.0)
                            : 0.0;
                        final dotColor = machineStatusColor(m.status, p);
                        final barColor = m.isOffline
                            ? p.textTertiary
                            : ratio >= 1.0
                                ? p.signalAmber
                                : p.textPrimary;

                        return Padding(
                          padding: const EdgeInsets.all(15),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  StatusDot(
                                    color: dotColor,
                                    size: 7,
                                    glow: m.isOnline,
                                  ),
                                  const SizedBox(width: 9),
                                  Expanded(
                                    child: Text(
                                      m.name,
                                      style: TextStyle(
                                        fontSize: 14.5,
                                        fontWeight: FontWeight.w500,
                                        color: p.textPrimary,
                                      ),
                                    ),
                                  ),
                                  Text(
                                    '${m.activeMissions}/$maxM',
                                    style: TextStyle(
                                      fontSize: 12.5,
                                      fontWeight: FontWeight.w600,
                                      color: p.textSecondary,
                                      fontFeatures: const [
                                        FontFeature.tabularFigures(),
                                      ],
                                    ),
                                  ),
                                  const SizedBox(width: 12),
                                  LinearButton(
                                    key: Key('fleet_drain_btn_${m.id}'),
                                    label: m.isDraining ? 'Resume' : 'Drain',
                                    variant: LinearButtonVariant.secondary,
                                    compact: true,
                                    onPressed: (store.actionBusy || m.isOffline)
                                        ? null
                                        : () => _toggleDrain(context, m),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 10),
                              ClipRRect(
                                borderRadius: BorderRadius.circular(999),
                                child: LinearProgressIndicator(
                                  value: ratio,
                                  minHeight: 3,
                                  backgroundColor: p.borderSubtle,
                                  valueColor: AlwaysStoppedAnimation(barColor),
                                ),
                              ),
                              const SizedBox(height: 8),
                              Text(
                                '${m.status} · ${m.openEscalations} escalations · seen ${formatRelativeAge(m.lastSeenAgeSec)}',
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
                        );
                      }).toList(),
                    ),

                  const SizedBox(height: 26),
                  const LinearSectionHeader(title: 'Scheduler'),
                  LinearGroup(
                    children: [
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 15,
                          vertical: 12,
                        ),
                        child: Row(
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    'Auto-Dispatch',
                                    style: TextStyle(
                                      fontSize: 14,
                                      fontWeight: FontWeight.w500,
                                      color: p.textPrimary,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    'Assign queued missions when capacity frees up.',
                                    style: TextStyle(
                                      fontSize: 12,
                                      color: p.textTertiary,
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
                      ),
                      Padding(
                        padding: const EdgeInsets.all(15),
                        child: LinearLabeledField(
                          label: 'Dispatch Policy',
                          child: DropdownButtonFormField<String>(
                            key: const Key('fleet_policy_dropdown'),
                            initialValue: scheduler.policy,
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
                        ),
                      ),
                    ],
                  ),

                  const SizedBox(height: 26),
                  const LinearSectionHeader(title: 'Appearance'),
                  LinearSegmentedControl<ThemeMode>(
                    value: store.themeMode,
                    options: const [
                      (value: ThemeMode.system, label: 'System'),
                      (value: ThemeMode.light, label: 'Light'),
                      (value: ThemeMode.dark, label: 'Dark'),
                    ],
                    onChanged: (mode) => store.setThemeMode(mode),
                  ),

                  const SizedBox(height: 26),
                  const LinearSectionHeader(title: 'Version'),
                  _VersionCard(store: store),

                  const SizedBox(height: 28),
                  LinearButton(
                    key: const Key('fleet_disconnect_btn'),
                    label: 'Disconnect Device',
                    variant: LinearButtonVariant.destructive,
                    expand: true,
                    onPressed: () => _confirmDisconnect(context),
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

class _VersionCard extends StatelessWidget {
  const _VersionCard({required this.store});

  final FleetStore store;

  Future<void> _copy(BuildContext context, String label, String value) async {
    await Clipboard.setData(ClipboardData(text: value));
    HapticFeedback.selectionClick();
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Copied $label: $value')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final appLabel = AppBuildInfo.formatVersion(
      installed: store.installedVersion,
    );
    final hubBuild = store.serverBuild;
    final hubLabel = hubBuild?.displayLabel ?? '';

    Widget row({
      required Key key,
      required String title,
      required String value,
    }) {
      return InkWell(
        key: key,
        onTap: () => _copy(context, title, value),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 12),
          child: Row(
            children: [
              Text(
                title,
                style: TextStyle(
                  fontSize: 13.5,
                  fontWeight: FontWeight.w500,
                  color: p.textSecondary,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  value,
                  textAlign: TextAlign.right,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12.5,
                    fontFamily: 'monospace',
                    color: p.textPrimary,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ),
              const SizedBox(width: 6),
              Icon(
                Icons.copy_rounded,
                size: 14,
                color: p.textTertiary,
              ),
            ],
          ),
        ),
      );
    }

    return LinearGroup(
      children: [
        row(
          key: const Key('fleet_app_version_row'),
          title: 'App',
          value: appLabel,
        ),
        if (hubLabel.isNotEmpty)
          row(
            key: const Key('fleet_hub_version_row'),
            title: 'Hub',
            value: hubLabel,
          ),
      ],
    );
  }
}
