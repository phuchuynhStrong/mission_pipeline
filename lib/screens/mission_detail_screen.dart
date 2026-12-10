import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/lane_timeline.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';

/// Displays mission hero, segmented stage progress, compact Transfer/Retry bar,
/// CustomPainter lane timeline above the fold, Artifacts, and Events.
class MissionDetailScreen extends StatefulWidget {
  const MissionDetailScreen({
    super.key,
    required this.store,
    required this.summary,
  });

  final FleetStore store;
  final MissionSummary summary;

  @override
  State<MissionDetailScreen> createState() => _MissionDetailScreenState();
}

class _MissionDetailScreenState extends State<MissionDetailScreen> {
  MissionDetail? _detail;
  bool _loading = true;
  String? _error;
  String? _selectedTransferMachineId;
  String _selectedRetryStage = 'current';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final d = await widget.store.fetchMissionDetail(
        widget.summary.repoSlug,
        widget.summary.id,
        machineId: widget.summary.machineId,
      );
      if (!mounted) return;
      setState(() {
        _detail = d;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    }
  }

  Future<void> _transferMission(MissionSummary mission, String toMachineId) async {
    HapticFeedback.mediumImpact();
    try {
      await widget.store.transferMission(
        mission.repoSlug,
        mission.id,
        toMachineId: toMachineId,
        fromMachineId: mission.machineId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Transfer initiated to $toMachineId')),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Transfer failed: $e')),
        );
      }
    }
  }

  Future<void> _retryMission(MissionSummary mission) async {
    HapticFeedback.mediumImpact();
    try {
      await widget.store.retryMission(
        mission.repoSlug,
        mission.id,
        stage: _selectedRetryStage,
        machineId: mission.machineId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Retry requested for $_selectedRetryStage')),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Retry failed: $e')),
        );
      }
    }
  }

  void _openArtifact(MissionSummary mission, ArtifactRef artifact) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => ArtifactViewerScreen(
          title: artifact.label,
          loader: () => widget.store.fetchMissionArtifact(
            mission.repoSlug,
            mission.id,
            artifact.index,
            machineId: mission.machineId,
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final mission = _detail?.mission ?? widget.summary;
        final scheme = Theme.of(context).colorScheme;
        final isDark = Theme.of(context).brightness == Brightness.dark;
        final transferTargets = widget.store.state.machines
            .where((m) => m.isOnline && m.id != mission.machineId)
            .toList(growable: false);

        final effectiveTarget = transferTargets.any(
          (m) => m.id == _selectedTransferMachineId,
        )
            ? _selectedTransferMachineId
            : (transferTargets.isNotEmpty ? transferTargets.first.id : null);

        final retryStages = <String>[
          'current',
          ...mission.stagesOrder.where((s) => s != 'current'),
        ];
        if (!retryStages.contains(_selectedRetryStage)) {
          _selectedRetryStage = 'current';
        }

        return Scaffold(
          appBar: AppBar(
            title: Text(mission.ticket ?? mission.id),
            actions: [
              IconButton(
                tooltip: 'Refresh',
                onPressed: _loading ? null : _load,
                icon: const Icon(Icons.refresh_rounded),
              ),
            ],
          ),
          body: AdaptivePageBody(
            child: RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
                children: [
                  // Hero Card
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            children: [
                              StatusPill(
                                label: mission.stage ?? 'unknown',
                                color: stageStatusColor(
                                  mission.stage,
                                  mission.status,
                                  waiting: mission.waiting,
                                ),
                              ),
                              if (mission.status != null)
                                StatusPill(
                                  label: mission.status!,
                                  color: FleetColors.slateMuted,
                                ),
                              if (mission.machineName != null)
                                MachineBadge(
                                  name: mission.machineName!,
                                  status: mission.machineStatus,
                                ),
                              if (mission.autopilot)
                                const StatusPill(
                                  label: 'Autopilot',
                                  color: FleetColors.emerald,
                                  icon: Icons.bolt_rounded,
                                ),
                              if (mission.prNumber != null)
                                StatusPill(
                                  label: 'PR #${mission.prNumber}',
                                  color: scheme.primary,
                                  icon: Icons.merge_type_rounded,
                                ),
                            ],
                          ),
                          const SizedBox(height: 12),
                          Text(
                            mission.displayTitle,
                            style: Theme.of(context).textTheme.titleLarge,
                          ),
                          const SizedBox(height: 6),
                          Text(
                            '${mission.repoSlug} / ${mission.id}',
                            style: Theme.of(context).textTheme.bodySmall?.copyWith(
                              color: scheme.onSurfaceVariant,
                              fontFamily: 'monospace',
                            ),
                          ),
                          if (_detail?.git.branch != null) ...[
                            const SizedBox(height: 4),
                            Row(
                              children: [
                                Icon(
                                  Icons.account_tree_outlined,
                                  size: 14,
                                  color: scheme.onSurfaceVariant,
                                ),
                                const SizedBox(width: 5),
                                Expanded(
                                  child: Text(
                                    _detail!.git.branch!,
                                    style: Theme.of(context)
                                        .textTheme
                                        .bodySmall
                                        ?.copyWith(
                                          color: scheme.onSurfaceVariant,
                                          fontFamily: 'monospace',
                                        ),
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                              ],
                            ),
                          ],
                          if (mission.stagesOrder.isNotEmpty) ...[
                            const SizedBox(height: 14),
                            StageProgressBar(
                              stagesOrder: mission.stagesOrder,
                              stagesSummary: mission.stagesSummary,
                              currentStage: mission.stage,
                              waiting: mission.waiting,
                            ),
                          ],
                          if (mission.attention != null &&
                              mission.attention!.isNotEmpty) ...[
                            const SizedBox(height: 12),
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.symmetric(
                                horizontal: 12,
                                vertical: 10,
                              ),
                              decoration: BoxDecoration(
                                color: FleetColors.amber.withValues(
                                  alpha: isDark ? 0.16 : 0.11,
                                ),
                                borderRadius: BorderRadius.circular(10),
                                border: Border.all(
                                  color: FleetColors.amber.withValues(
                                    alpha: isDark ? 0.34 : 0.28,
                                  ),
                                ),
                              ),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  const Icon(
                                    Icons.warning_amber_rounded,
                                    size: 16,
                                    color: FleetColors.amber,
                                  ),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Text(
                                      mission.attention!,
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(
                                            fontWeight: FontWeight.w600,
                                            color: isDark
                                                ? FleetColors.amberLightText
                                                : FleetColors.amberDarkText,
                                          ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),

                  const SizedBox(height: 18),

                  // Agent Lane Timeline — promoted above the fold
                  Text(
                    'Agent Lane Timeline',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  if (_loading)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          children: List.generate(
                            3,
                            (i) => Container(
                              height: 18,
                              margin: EdgeInsets.only(bottom: i == 2 ? 0 : 10),
                              decoration: BoxDecoration(
                                color: scheme.surfaceContainerHighest,
                                borderRadius: BorderRadius.circular(6),
                              ),
                            ),
                          ),
                        ),
                      ),
                    )
                  else if (_error != null)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Text(
                          'Could not load full mission detail: $_error',
                          style: TextStyle(color: scheme.error),
                        ),
                      ),
                    )
                  else if (_detail != null) ...[
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: LaneTimelineWidget(timeline: _detail!.timeline),
                      ),
                    ),
                    const SizedBox(height: 18),

                    // Artifacts
                    Text(
                      'Artifacts (${_detail!.artifacts.length})',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    if (_detail!.artifacts.isEmpty)
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Text(
                            'No artifacts published for this mission yet.',
                            style: Theme.of(context)
                                .textTheme
                                .bodySmall
                                ?.copyWith(color: scheme.onSurfaceVariant),
                          ),
                        ),
                      )
                    else
                      Card(
                        child: Column(
                          children: [
                            for (var i = 0; i < _detail!.artifacts.length; i++) ...[
                              if (i > 0) const Divider(height: 1),
                              Builder(
                                builder: (context) {
                                  final art = _detail!.artifacts[i];
                                  return ListTile(
                                    key: Key('artifact_tile_${art.index}'),
                                    leading: Container(
                                      width: 34,
                                      height: 34,
                                      decoration: BoxDecoration(
                                        color: scheme.surfaceContainerHighest,
                                        borderRadius: BorderRadius.circular(9),
                                      ),
                                      child: Icon(
                                        art.isHtml
                                            ? Icons.web_outlined
                                            : art.kind == 'url'
                                                ? Icons.open_in_new_rounded
                                                : Icons.description_outlined,
                                        size: 18,
                                      ),
                                    ),
                                    title: Text(
                                      art.label,
                                      style: Theme.of(context).textTheme.titleSmall,
                                    ),
                                    subtitle: Text(
                                      art.isHtml ? 'HTML preview' : (art.format ?? art.kind),
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(color: scheme.onSurfaceVariant),
                                    ),
                                    trailing: art.previewable
                                        ? const Icon(Icons.chevron_right_rounded)
                                        : null,
                                    onTap: art.previewable
                                        ? () => _openArtifact(mission, art)
                                        : null,
                                  );
                                },
                              ),
                            ],
                          ],
                        ),
                      ),
                  ],

                  const SizedBox(height: 18),

                  // Mission Controls (Transfer & Retry)
                  Text(
                    'Mission Controls',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: DropdownButtonFormField<String>(
                                  key: const Key('detail_transfer_dropdown'),
                                  initialValue: effectiveTarget,
                                  decoration: const InputDecoration(
                                    labelText: 'Transfer to Mac',
                                  ),
                                  items: transferTargets
                                      .map(
                                        (m) => DropdownMenuItem(
                                          value: m.id,
                                          child: Text(m.name),
                                        ),
                                      )
                                      .toList(),
                                  onChanged: transferTargets.isEmpty
                                      ? null
                                      : (v) => setState(
                                            () => _selectedTransferMachineId = v,
                                          ),
                                ),
                              ),
                              const SizedBox(width: 10),
                              FilledButton.tonalIcon(
                                key: const Key('detail_transfer_btn'),
                                onPressed: (widget.store.actionBusy ||
                                        effectiveTarget == null)
                                    ? null
                                    : () => _transferMission(
                                          mission,
                                          effectiveTarget,
                                        ),
                                icon: const Icon(Icons.swap_horiz_rounded),
                                label: const Text('Transfer'),
                              ),
                            ],
                          ),
                          const SizedBox(height: 12),
                          Row(
                            children: [
                              Expanded(
                                child: DropdownButtonFormField<String>(
                                  key: const Key('detail_retry_stage_dropdown'),
                                  initialValue: _selectedRetryStage,
                                  decoration: const InputDecoration(
                                    labelText: 'Retry Stage',
                                  ),
                                  items: retryStages
                                      .map(
                                        (s) => DropdownMenuItem(
                                          value: s,
                                          child: Text(s),
                                        ),
                                      )
                                      .toList(),
                                  onChanged: (v) {
                                    if (v != null) {
                                      setState(() => _selectedRetryStage = v);
                                    }
                                  },
                                ),
                              ),
                              const SizedBox(width: 10),
                              OutlinedButton.icon(
                                key: const Key('detail_retry_btn'),
                                onPressed: widget.store.actionBusy
                                    ? null
                                    : () => _retryMission(mission),
                                icon: const Icon(Icons.replay_rounded),
                                label: const Text('Retry'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),

                  if (_detail != null && _detail!.events.isNotEmpty) ...[
                    const SizedBox(height: 18),
                    Text(
                      'Recent Events',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 8),
                    Card(
                      child: Column(
                        children: [
                          for (var i = 0;
                              i < _detail!.events.reversed.take(12).length;
                              i++) ...[
                            if (i > 0) const Divider(height: 1),
                            Builder(
                              builder: (context) {
                                final ev =
                                    _detail!.events.reversed.elementAt(i);
                                return ListTile(
                                  dense: true,
                                  title: Text(ev.text),
                                  subtitle: ev.at != null
                                      ? Text(
                                          ev.at!,
                                          style: Theme.of(context)
                                              .textTheme
                                              .bodySmall
                                              ?.copyWith(
                                                color: scheme.onSurfaceVariant,
                                              ),
                                        )
                                      : null,
                                );
                              },
                            ),
                          ],
                        ],
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}
