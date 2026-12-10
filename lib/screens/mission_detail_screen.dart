import 'package:flutter/material.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../widgets/lane_timeline.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';

/// Displays mission hero, stage status, CustomPainter lane timeline, Transfer/Retry controls, and Artifacts.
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
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          body: RefreshIndicator(
            onRefresh: _load,
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                // Hero Card
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Wrap(
                          spacing: 8,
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
                                color: scheme.secondary,
                              ),
                            if (mission.machineName != null)
                              MachineBadge(
                                name: mission.machineName!,
                                status: mission.machineStatus,
                              ),
                            if (mission.autopilot)
                              const StatusPill(
                                label: 'Autopilot',
                                color: Color(0xFF10B981),
                                icon: Icons.bolt,
                              ),
                            if (mission.prNumber != null)
                              StatusPill(
                                label: 'PR #${mission.prNumber}',
                                color: const Color(0xFF6366F1),
                                icon: Icons.merge_type,
                              ),
                          ],
                        ),
                        const SizedBox(height: 10),
                        Text(
                          mission.displayTitle,
                          style: Theme.of(context)
                              .textTheme
                              .titleLarge
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          '${mission.repoSlug} / ${mission.id}',
                          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            color: scheme.onSurfaceVariant,
                            fontFamily: 'monospace',
                          ),
                        ),
                        if (_detail?.git.branch != null) ...[
                          const SizedBox(height: 6),
                          Text(
                            'Branch: ${_detail!.git.branch!}',
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ],
                        if (mission.attention != null &&
                            mission.attention!.isNotEmpty) ...[
                          const SizedBox(height: 10),
                          Container(
                            width: double.infinity,
                            padding: const EdgeInsets.all(10),
                            decoration: BoxDecoration(
                              color: const Color(0xFFF59E0B)
                                  .withValues(alpha: 0.14),
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: Text(
                              'Attention: ${mission.attention!}',
                              style: Theme.of(context)
                                  .textTheme
                                  .bodySmall
                                  ?.copyWith(fontWeight: FontWeight.w600),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),

                if (mission.stagesOrder.isNotEmpty) ...[
                  const SizedBox(height: 14),
                  Text(
                    'Stages',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: mission.stagesOrder.map((st) {
                      final info = mission.stagesSummary[st];
                      final color = stageStatusColor(st, info?.status);
                      return StatusPill(
                        label: info?.status != null
                            ? '$st · ${info!.status}'
                            : st,
                        color: color,
                      );
                    }).toList(),
                  ),
                ],

                const SizedBox(height: 16),

                // Actions: Transfer to Mac & Retry
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Mission Controls',
                          style: Theme.of(context)
                              .textTheme
                              .titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                        const SizedBox(height: 12),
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

                const SizedBox(height: 16),

                if (_loading)
                  const Padding(
                    padding: EdgeInsets.all(24),
                    child: Center(child: CircularProgressIndicator()),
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
                  // Lane Timeline (CustomPainter)
                  Text(
                    'Agent Lane Timeline',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: LaneTimelineWidget(timeline: _detail!.timeline),
                    ),
                  ),
                  const SizedBox(height: 16),

                  // Artifacts
                  Text(
                    'Artifacts (${_detail!.artifacts.length})',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                  if (_detail!.artifacts.isEmpty)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Text(
                          'No artifacts available yet.',
                          style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                      ),
                    )
                  else
                    Card(
                      child: Column(
                        children: _detail!.artifacts.map((art) {
                          return ListTile(
                            key: Key('artifact_tile_${art.index}'),
                            leading: Icon(
                              art.isHtml
                                  ? Icons.web_outlined
                                  : art.kind == 'url'
                                      ? Icons.open_in_new
                                      : Icons.description_outlined,
                            ),
                            title: Text(art.label),
                            subtitle: Text(
                              art.format ?? art.kind,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            trailing: art.previewable
                                ? const Icon(Icons.chevron_right)
                                : null,
                            onTap: art.previewable
                                ? () => _openArtifact(mission, art)
                                : null,
                          );
                        }).toList(),
                      ),
                    ),

                  if (_detail!.events.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Text(
                      'Recent Events',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Card(
                      child: Column(
                        children: _detail!.events.reversed.take(12).map((ev) {
                          return ListTile(
                            dense: true,
                            title: Text(ev.text),
                            subtitle: ev.at != null ? Text(ev.at!) : null,
                          );
                        }).toList(),
                      ),
                    ),
                  ],
                ],
                const SizedBox(height: 24),
              ],
            ),
          ),
        );
      },
    );
  }
}
