import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/compact_rows.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';
import 'linear_issue_screen.dart';
import 'mission_detail_screen.dart';

final _linearKeyPattern = RegExp(r'^[A-Za-z][A-Za-z0-9]*-\d+$');

/// Responsive Linear-style Epic Detail view — typographic hero, merged
/// progress bar, Autopilot toggle, wave-based Build Order (stacked on phones,
/// horizontal columns on tablets/desktops), tappable child missions, previewable
/// Order Page / artifacts, and activity log.
class EpicDetailScreen extends StatefulWidget {
  const EpicDetailScreen({
    super.key,
    required this.store,
    required this.summary,
  });

  final FleetStore store;
  final EpicSummary summary;

  @override
  State<EpicDetailScreen> createState() => _EpicDetailScreenState();
}

class _EpicDetailScreenState extends State<EpicDetailScreen> {
  EpicDetail? _detail;
  bool _loading = true;
  String? _error;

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
      final d = await widget.store.fetchEpicDetail(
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

  Future<void> _toggleAutopilot(EpicSummary epic) async {
    HapticFeedback.mediumImpact();
    final next = !epic.autopilot;
    try {
      await widget.store.setEpicAutopilot(
        epic.repoSlug,
        epic.id,
        autopilot: next,
        machineId: epic.machineId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Autopilot ${next ? 'enabled' : 'disabled'} for ${epic.ticket ?? epic.id}',
            ),
          ),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Autopilot update failed: $e')),
        );
      }
    }
  }

  static const _preBuildStages = <String>{
    'read',
    'validate',
    'scope',
    'spec',
    'plan',
    'queue',
  };

  int _preBuildChildCount(EpicSummary epic) {
    return epic.children
        .where((c) => c.stage == null || c.stage!.isEmpty || _preBuildStages.contains(c.stage))
        .length;
  }

  Future<void> _regroupEpic(EpicSummary epic, int preBuildCount) async {
    HapticFeedback.mediumImpact();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Re-group into chunks?'),
        content: Text(
          'Re-group $preBuildCount pre-build child missions of ${epic.ticket ?? epic.id} into 2–4 ticket chunks?\n\n'
          'Pre-build child missions will be replaced by chunked bundles; missions already in build/PR/merged stay untouched.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Re-group'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await widget.store.regroupEpic(
        epic.repoSlug,
        epic.id,
        machineId: epic.machineId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Re-grouping ${epic.ticket ?? epic.id} into chunks…',
            ),
          ),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Re-group failed: $e')),
        );
      }
    }
  }

  void _openArtifact(EpicSummary epic, ArtifactRef artifact) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => ArtifactViewerScreen(
          title: '${epic.ticket ?? epic.id} · ${artifact.label}',
          loader: () => widget.store.fetchEpicArtifact(
            epic.repoSlug,
            epic.id,
            artifact.index,
            machineId: epic.machineId,
          ),
        ),
      ),
    );
  }

  void _openChildMission(EpicSummary epic, EpicChild child) {
    final existing = widget.store.state.missions.where(
      (m) => m.repoSlug == epic.repoSlug && m.id == child.id,
    );
    final summary = existing.isNotEmpty
        ? existing.first
        : MissionSummary(
            repoSlug: epic.repoSlug,
            id: child.id,
            ticket: child.ticket,
            title: child.title,
            stage: child.stage,
            waiting: child.waiting,
            terminal: child.terminal,
            merged: child.merged,
            epic: epic.id,
            waitsFor: child.waitsFor,
            machineId: epic.machineId,
            machineName: epic.machineName,
            machineStatus: epic.machineStatus,
          );
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => MissionDetailScreen(
          store: widget.store,
          summary: summary,
        ),
      ),
    );
  }

  void _openLinear(String ticket) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => LinearIssueScreen(
          store: widget.store,
          issueId: ticket,
        ),
      ),
    );
  }

  Color _childColor(EpicChild child, FleetPalette p) {
    if (child.merged) return p.signalGreen;
    if (child.waiting) return p.signalAmber;
    if (child.stage == 'aborted') return p.signalRed;
    if (child.stage == null || child.stage == 'queue') return p.textTertiary;
    return p.signalViolet;
  }

  String _childStageLabel(EpicChild child) {
    if (child.merged) return 'merged';
    if (child.waiting) return 'waiting';
    if (child.stage == null || child.stage!.isEmpty) return 'pending';
    return child.stage!;
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final storeEpic = widget.store.state.epics.where(
          (e) =>
              e.repoSlug == widget.summary.repoSlug &&
              e.id == widget.summary.id,
        );
        final epic = (_detail != null && _detail!.epic.id.isNotEmpty)
            ? _detail!.epic
            : (storeEpic.isNotEmpty ? storeEpic.first : widget.summary);

        final p = FleetPalette.of(context);
        final dotColor = stageStatusColor(
          epic.stage ?? epic.status,
          epic.status,
          palette: p,
        );
        final total = epic.totalChildren;
        final updatedAge = formatIsoAge(epic.updated);
        final linearTicket =
            (epic.ticket != null && _linearKeyPattern.hasMatch(epic.ticket!))
                ? epic.ticket!
                : null;
        final orderPageArtifact = _detail?.artifacts
            .where((a) => a.previewable && a.isHtml)
            .firstOrNull;

        final metaParts = <String>[
          'epic',
          if (epic.status != null && epic.status!.isNotEmpty) epic.status!,
          if (epic.machineName != null) epic.machineName!,
          if (epic.autopilot) 'Autopilot',
        ];

        // Map child id -> display key (ticket or id)
        final childKeyById = <String, String>{
          for (final c in epic.children) c.id: c.displayKey,
        };

        // Map child id -> list of wait edges
        final waitsByFrom = <String, List<EpicWaitEdge>>{};
        if (_detail != null) {
          for (final edge in _detail!.order.waits) {
            waitsByFrom.putIfAbsent(edge.from, () => []).add(edge);
          }
        }

        // Group children by wave
        final waveMap = <int, List<EpicChild>>{};
        for (final c in epic.children) {
          final w = _detail?.waves[c.id] ?? 1;
          waveMap.putIfAbsent(w, () => []).add(c);
        }
        final waveNumbers = waveMap.keys.toList()..sort();

        Widget buildWaveChildTile(EpicChild child, {bool compact = false}) {
          final color = _childColor(child, p);
          final stageLabel = _childStageLabel(child);
          final edges = waitsByFrom[child.id] ?? const <EpicWaitEdge>[];
          final waitLabels = edges.isNotEmpty
              ? edges.map((e) {
                  final target = childKeyById[e.to] ?? e.to;
                  return e.why.isNotEmpty ? '$target (${e.why})' : target;
                }).toList(growable: false)
              : child.waitsFor
                  .map((id) => childKeyById[id] ?? id)
                  .toList(growable: false);

          return InkWell(
            key: Key('epic_wave_child_${child.id}'),
            onTap: () => _openChildMission(epic, child),
            child: Padding(
              padding: EdgeInsets.symmetric(
                horizontal: compact ? 11 : 13,
                vertical: compact ? 9 : 10,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      StatusDot(
                        color: color,
                        size: 7,
                        glow: child.waiting,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          child.displayKey,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 12,
                            fontFamily: FleetTheme.monoFont,
                            fontWeight: FontWeight.w600,
                            color: p.textPrimary,
                          ),
                        ),
                      ),
                      const SizedBox(width: 6),
                      Text(
                        stageLabel,
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w500,
                          color: color,
                        ),
                      ),
                      const SizedBox(width: 4),
                      Icon(
                        Icons.chevron_right_rounded,
                        size: 14,
                        color: p.textTertiary,
                      ),
                    ],
                  ),
                  if (child.title != null && child.title!.isNotEmpty) ...[
                    const SizedBox(height: 3),
                    Padding(
                      padding: const EdgeInsets.only(left: 15),
                      child: Text(
                        child.title!,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 12.5,
                          color: p.textSecondary,
                          height: 1.3,
                        ),
                      ),
                    ),
                  ],
                  if (waitLabels.isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Padding(
                      padding: const EdgeInsets.only(left: 15),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(
                            Icons.subdirectory_arrow_right_rounded,
                            size: 13,
                            color: p.signalAmber,
                          ),
                          const SizedBox(width: 4),
                          Expanded(
                            child: Text(
                              'Waits for ${waitLabels.join(', ')}',
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 11.5,
                                color: p.signalAmber,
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
          );
        }

        Widget buildOrderSection(bool wideWaves) {
          return Column(
            key: const Key('epic_build_order_section'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: 'Build Order',
                count: waveNumbers.isNotEmpty ? waveNumbers.length : null,
              ),
              if (_loading && _detail == null)
                Container(
                  padding: const EdgeInsets.all(16),
                  decoration: BoxDecoration(
                    color: p.surface,
                    borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                    border: Border.all(color: p.border),
                  ),
                  child: Column(
                    children: List.generate(
                      3,
                      (i) => Container(
                        height: 16,
                        margin: EdgeInsets.only(bottom: i == 2 ? 0 : 10),
                        decoration: BoxDecoration(
                          color: p.surfaceRecessed,
                          borderRadius: BorderRadius.circular(4),
                        ),
                      ),
                    ),
                  ),
                )
              else if (_error != null && _detail == null)
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: p.signalRed.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                    border: Border.all(
                      color: p.signalRed.withValues(alpha: 0.25),
                    ),
                  ),
                  child: Text(
                    'Could not load epic detail: $_error',
                    style: TextStyle(fontSize: 13, color: p.signalRed),
                  ),
                )
              else if (epic.children.isEmpty)
                Container(
                  padding: const EdgeInsets.all(16),
                  decoration: BoxDecoration(
                    color: p.surface,
                    borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                    border: Border.all(color: p.border),
                  ),
                  child: Text(
                    'This epic has no child missions yet.',
                    style: TextStyle(fontSize: 13, color: p.textTertiary),
                  ),
                )
              else ...[
                if (_detail != null && !_detail!.order.ready) ...[
                  Container(
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 12,
                      vertical: 9,
                    ),
                    decoration: BoxDecoration(
                      color: p.signalAmber.withValues(alpha: 0.08),
                      borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
                      border: Border.all(
                        color: p.signalAmber.withValues(alpha: 0.24),
                      ),
                    ),
                    child: Row(
                      children: [
                        StatusDot(color: p.signalAmber, size: 6.5),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            'Order not finalized — child missions are still planning.',
                            style: TextStyle(
                              fontSize: 12.5,
                              color: p.signalAmber,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
                if (wideWaves && waveNumbers.length > 1)
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (var i = 0; i < waveNumbers.length; i++) ...[
                          if (i > 0)
                            Padding(
                              padding: const EdgeInsets.only(
                                top: 34,
                                left: 6,
                                right: 6,
                              ),
                              child: Icon(
                                Icons.arrow_forward_rounded,
                                size: 16,
                                color: p.textTertiary,
                              ),
                            ),
                          SizedBox(
                            width: 248,
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                Padding(
                                  padding: const EdgeInsets.only(
                                    left: 2,
                                    bottom: 6,
                                  ),
                                  child: Text(
                                    'WAVE ${waveNumbers[i]} · ${waveMap[waveNumbers[i]]!.length}',
                                    style: TextStyle(
                                      fontSize: 11,
                                      fontFamily: FleetTheme.monoFont,
                                      fontWeight: FontWeight.w600,
                                      letterSpacing: 0.4,
                                      color: p.textTertiary,
                                    ),
                                  ),
                                ),
                                LinearGroup(
                                  children: waveMap[waveNumbers[i]]!
                                      .map((c) => buildWaveChildTile(
                                            c,
                                            compact: true,
                                          ))
                                      .toList(growable: false),
                                ),
                              ],
                            ),
                          ),
                        ],
                      ],
                    ),
                  )
                else
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      for (var i = 0; i < waveNumbers.length; i++) ...[
                        if (i > 0) const SizedBox(height: 12),
                        Padding(
                          padding: const EdgeInsets.only(left: 2, bottom: 6),
                          child: Text(
                            'WAVE ${waveNumbers[i]} · ${waveMap[waveNumbers[i]]!.length} ${waveMap[waveNumbers[i]]!.length == 1 ? 'mission' : 'missions'}',
                            style: TextStyle(
                              fontSize: 11,
                              fontFamily: FleetTheme.monoFont,
                              fontWeight: FontWeight.w600,
                              letterSpacing: 0.4,
                              color: p.textTertiary,
                            ),
                          ),
                        ),
                        LinearGroup(
                          children: waveMap[waveNumbers[i]]!
                              .map(buildWaveChildTile)
                              .toList(growable: false),
                        ),
                      ],
                    ],
                  ),
              ],
            ],
          );
        }

        Widget buildChildMissionsSection(bool wide) {
          if (epic.children.isEmpty) return const SizedBox.shrink();
          final missionById = <String, MissionSummary>{
            for (final m in widget.store.state.missions)
              if (m.repoSlug == epic.repoSlug) m.id: m,
          };

          return Column(
            key: const Key('epic_missions_section'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: 'Child Missions',
                count: epic.children.length,
              ),
              LinearGroup(
                children: epic.children.map((child) {
                  final live = missionById[child.id];
                  if (live != null) {
                    final esc =
                        findOpenEscalationForMission(widget.store.state, live);
                    return CompactMissionRow(
                      mission: live,
                      wide: wide,
                      onTap: () => _openChildMission(epic, child),
                      onAnswer: esc != null
                          ? () => showQuickEscalationSheet(
                                context,
                                widget.store,
                                esc,
                              )
                          : null,
                    );
                  }
                  return buildWaveChildTile(child);
                }).toList(growable: false),
              ),
            ],
          );
        }

        Widget buildArtifactsSection() {
          if (_detail == null) return const SizedBox.shrink();
          return Column(
            key: const Key('epic_artifacts_section'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: 'Artifacts',
                count: _detail!.artifacts.length,
              ),
              if (_detail!.artifacts.isEmpty)
                Text(
                  'No epic artifacts generated yet.',
                  style: TextStyle(fontSize: 13, color: p.textTertiary),
                )
              else
                LinearGroup(
                  children: _detail!.artifacts.map((art) {
                    return InkWell(
                      key: Key('epic_artifact_tile_${art.index}'),
                      onTap: art.previewable
                          ? () => _openArtifact(epic, art)
                          : null,
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 11,
                        ),
                        child: Row(
                          children: [
                            Icon(
                              art.isHtml
                                  ? Icons.web_outlined
                                  : Icons.description_outlined,
                              size: 16,
                              color: p.textTertiary,
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Text(
                                art.label,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 13.5,
                                  fontWeight: FontWeight.w500,
                                  color: p.textPrimary,
                                ),
                              ),
                            ),
                            Text(
                              art.isHtml
                                  ? 'HTML'
                                  : (art.format ?? art.kind).toUpperCase(),
                              style: TextStyle(
                                fontSize: 11,
                                fontFamily: FleetTheme.monoFont,
                                color: p.textTertiary,
                              ),
                            ),
                            if (art.previewable) ...[
                              const SizedBox(width: 6),
                              Icon(
                                Icons.chevron_right_rounded,
                                size: 16,
                                color: p.textTertiary,
                              ),
                            ],
                          ],
                        ),
                      ),
                    );
                  }).toList(growable: false),
                ),
            ],
          );
        }

        Widget buildMetadataSection() {
          final rows = <(String, String)>[
            ('Epic ID', epic.id),
            if (epic.ticket != null && epic.ticket!.isNotEmpty)
              ('Ticket', epic.ticket!),
            ('Repository', epic.repoSlug),
            ('Status', epic.status ?? epic.stage ?? 'unknown'),
            if (total > 0) ('Progress', '${epic.merged} / $total merged'),
            if (epic.machineName != null) ('Machine', epic.machineName!),
            if (updatedAge != null) ('Updated', '$updatedAge ago'),
          ];
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const LinearSectionHeader(title: 'Metadata'),
              LinearGroup(
                children: rows.map((entry) {
                  return Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 13,
                      vertical: 9,
                    ),
                    child: Row(
                      children: [
                        SizedBox(
                          width: 96,
                          child: Text(
                            entry.$1,
                            style: TextStyle(
                              fontSize: 12,
                              color: p.textTertiary,
                            ),
                          ),
                        ),
                        Expanded(
                          child: Text(
                            entry.$2,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            textAlign: TextAlign.right,
                            style: TextStyle(
                              fontSize: 12.5,
                              fontFamily: entry.$1 == 'Epic ID' ||
                                      entry.$1 == 'Ticket'
                                  ? FleetTheme.monoFont
                                  : null,
                              fontWeight: FontWeight.w500,
                              color: p.textPrimary,
                            ),
                          ),
                        ),
                      ],
                    ),
                  );
                }).toList(growable: false),
              ),
            ],
          );
        }

        Widget buildActivitySection() {
          if (_detail == null || _detail!.events.isEmpty) {
            return const SizedBox.shrink();
          }
          return Column(
            key: const Key('epic_activity_section'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: 'Activity',
                count: _detail!.events.length,
              ),
              LinearGroup(
                children: _detail!.events.reversed.take(16).map((ev) {
                  return Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 13,
                      vertical: 9,
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (ev.at != null && ev.at!.isNotEmpty) ...[
                          SizedBox(
                            width: 48,
                            child: Text(
                              ev.at!,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 11,
                                fontFamily: FleetTheme.monoFont,
                                color: p.textTertiary,
                              ),
                            ),
                          ),
                          const SizedBox(width: 8),
                        ],
                        Expanded(
                          child: Text(
                            ev.text,
                            style: TextStyle(
                              fontSize: 12.5,
                              color: p.textSecondary,
                            ),
                          ),
                        ),
                      ],
                    ),
                  );
                }).toList(growable: false),
              ),
            ],
          );
        }

        return Scaffold(
          appBar: AppBar(
            title: Text(
              epic.ticket ?? epic.id,
              style: TextStyle(
                fontSize: 15,
                fontFamily: FleetTheme.monoFont,
                fontWeight: FontWeight.w500,
                color: p.textSecondary,
              ),
            ),
            actions: [
              IconButton(
                tooltip: 'Refresh',
                onPressed: _loading ? null : _load,
                icon: const Icon(Icons.refresh_rounded, size: 19),
              ),
              const SizedBox(width: 8),
            ],
          ),
          body: LayoutBuilder(
            builder: (context, constraints) {
              final isTwoCol =
                  constraints.maxWidth >= FleetTheme.twoColumnBreakpoint;
              final wide = constraints.maxWidth >= FleetTheme.railBreakpoint;
              final hPad =
                  FleetTheme.pageHorizontalPadding(constraints.maxWidth);

              return AdaptivePageBody(
                maxWidth: isTwoCol
                    ? FleetTheme.wideContentWidth
                    : FleetTheme.maxContentWidth,
                child: RefreshIndicator(
                  onRefresh: _load,
                  child: ListView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: EdgeInsets.fromLTRB(hPad, 8, hPad, 40),
                    children: [
                      // Typographic Hero
                      Row(
                        children: [
                          Icon(
                            Icons.layers_rounded,
                            size: 14,
                            color: dotColor,
                          ),
                          const SizedBox(width: 7),
                          Expanded(
                            child: Text(
                              metaParts.join(' · '),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 12.5,
                                fontWeight: FontWeight.w500,
                                color: p.textSecondary,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Text(
                        epic.displayTitle,
                        style: Theme.of(context).textTheme.headlineSmall,
                      ),
                      const SizedBox(height: 6),
                      Wrap(
                        spacing: 12,
                        runSpacing: 4,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            '${epic.repoSlug}/${epic.id}',
                            style: TextStyle(
                              fontSize: 12,
                              fontFamily: FleetTheme.monoFont,
                              color: p.textTertiary,
                            ),
                          ),
                          if (total > 0)
                            InlineStatusLabel(
                              label: '${epic.merged}/$total merged',
                              color: epic.merged >= total
                                  ? p.signalGreen
                                  : p.signalViolet,
                            ),
                          if (epic.waits > 0)
                            InlineStatusLabel(
                              label: '${epic.waits} waits',
                              color: p.signalAmber,
                            ),
                          if (updatedAge != null)
                            Text(
                              'Updated $updatedAge ago',
                              style: TextStyle(
                                fontSize: 12,
                                color: p.textTertiary,
                              ),
                            ),
                        ],
                      ),

                      // Merged progress bar
                      if (total > 0) ...[
                        const SizedBox(height: 12),
                        ClipRRect(
                          borderRadius: BorderRadius.circular(999),
                          child: SizedBox(
                            height: 4,
                            child: LinearProgressIndicator(
                              value: epic.progressRatio,
                              backgroundColor: p.border,
                              valueColor: AlwaysStoppedAnimation<Color>(
                                epic.merged >= total
                                    ? p.signalGreen
                                    : p.signalViolet,
                              ),
                            ),
                          ),
                        ),
                      ],

                      // Action buttons (wrap cleanly on narrow phones)
                      if (!epic.terminal ||
                          orderPageArtifact != null ||
                          linearTicket != null) ...[
                        const SizedBox(height: 14),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            if (!epic.terminal)
                              LinearButton(
                                key: const Key('epic_autopilot_toggle'),
                                label: epic.autopilot
                                    ? 'Autopilot: On'
                                    : 'Autopilot: Off',
                                icon: epic.autopilot
                                    ? Icons.bolt_rounded
                                    : Icons.bolt_outlined,
                                variant: epic.autopilot
                                    ? LinearButtonVariant.primary
                                    : LinearButtonVariant.secondary,
                                compact: true,
                                onPressed: widget.store.actionBusy
                                    ? null
                                    : () => _toggleAutopilot(epic),
                              ),
                            if (!epic.terminal &&
                                epic.status != 'chunking' &&
                                _preBuildChildCount(epic) >= 2)
                              LinearButton(
                                key: const Key('epic_regroup_btn'),
                                label:
                                    'Re-group (${_preBuildChildCount(epic)})',
                                icon: Icons.layers_outlined,
                                variant: LinearButtonVariant.secondary,
                                compact: true,
                                onPressed: widget.store.actionBusy
                                    ? null
                                    : () => _regroupEpic(
                                        epic,
                                        _preBuildChildCount(epic),
                                      ),
                              ),
                            if (orderPageArtifact != null)
                              LinearButton(
                                key: const Key('epic_order_page_btn'),
                                label: 'Order Page',
                                icon: Icons.web_outlined,
                                variant: LinearButtonVariant.secondary,
                                compact: true,
                                onPressed: () =>
                                    _openArtifact(epic, orderPageArtifact),
                              ),
                            if (linearTicket != null)
                              LinearButton(
                                key: const Key('epic_linear_btn'),
                                label: 'Linear',
                                icon: Icons.open_in_new_rounded,
                                variant: LinearButtonVariant.secondary,
                                compact: true,
                                onPressed: () => _openLinear(linearTicket),
                              ),
                          ],
                        ),
                      ],

                      const SizedBox(height: 22),

                      if (isTwoCol)
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(
                              flex: 6,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  buildOrderSection(true),
                                  if (epic.children.isNotEmpty) ...[
                                    const SizedBox(height: 22),
                                    buildChildMissionsSection(wide),
                                  ],
                                  if (_detail != null &&
                                      _detail!.events.isNotEmpty) ...[
                                    const SizedBox(height: 22),
                                    buildActivitySection(),
                                  ],
                                ],
                              ),
                            ),
                            const SizedBox(width: 24),
                            Expanded(
                              flex: 4,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  if (_detail != null) ...[
                                    buildArtifactsSection(),
                                    const SizedBox(height: 22),
                                  ],
                                  buildMetadataSection(),
                                ],
                              ),
                            ),
                          ],
                        )
                      else ...[
                        buildOrderSection(wide),
                        if (epic.children.isNotEmpty) ...[
                          const SizedBox(height: 22),
                          buildChildMissionsSection(wide),
                        ],
                        if (_detail != null) ...[
                          const SizedBox(height: 22),
                          buildArtifactsSection(),
                        ],
                        const SizedBox(height: 22),
                        buildMetadataSection(),
                        if (_detail != null && _detail!.events.isNotEmpty) ...[
                          const SizedBox(height: 22),
                          buildActivitySection(),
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
