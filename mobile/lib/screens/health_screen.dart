import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';

/// Factory Health & Precheck A/B Scoreboard — 30-day KPI strip, round-robin
/// `autogate` vs `wb-ai-check` comparison, proposals review, evals, and merge log.
class HealthScreen extends StatefulWidget {
  const HealthScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<HealthScreen> createState() => _HealthScreenState();
}

class _HealthScreenState extends State<HealthScreen> {
  String _surface = 'all';
  String _kind = 'all';
  bool _showAllMerges = false;

  @override
  void initState() {
    super.initState();
    if (widget.store.health == null && widget.store.isConnected) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        widget.store.refreshHealth();
      });
    }
  }

  Future<void> _decideProposal(ProposalItem p, String decision) async {
    final ctrl = TextEditingController();
    final note = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(
          decision == 'approved' ? 'Approve Proposal' : 'Reject Proposal',
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(p.title),
            const SizedBox(height: 12),
            TextField(
              controller: ctrl,
              decoration: const InputDecoration(hintText: 'Note (optional)'),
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
            key: const Key('health_proposal_decide_confirm'),
            label: decision == 'approved' ? 'Approve' : 'Reject',
            variant: decision == 'approved'
                ? LinearButtonVariant.primary
                : LinearButtonVariant.destructive,
            compact: true,
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (note == null) return;
    HapticFeedback.mediumImpact();
    try {
      await widget.store.decideProposal(
        p.id,
        decision,
        note: note.isEmpty ? null : note,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Proposal $decision')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Decision failed: $e')),
        );
      }
    }
  }

  static String _formatDuration(double? sec) {
    if (sec == null) return '—';
    if (sec < 60) return '${sec.round()}s';
    final min = sec / 60.0;
    return '${min.toStringAsFixed(1)}m';
  }

  static String _formatPct(num? v) => v == null ? '—' : '${v.round()}%';

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final store = widget.store;
        final p = FleetPalette.of(context);
        final health = store.health;
        final proposals = store.proposals;
        final loading = store.healthLoading;
        final error = store.healthError;

        return Scaffold(
          appBar: AppBar(
            title: const Text('Health'),
            actions: [
              IconButton(
                tooltip: 'Refresh',
                onPressed: loading ? null : () => store.refreshHealth(),
                icon: const Icon(Icons.refresh_rounded, size: 19),
              ),
              const SizedBox(width: 8),
            ],
          ),
          body: AdaptivePageBody(
            child: RefreshIndicator(
              onRefresh: () => store.refreshHealth(),
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 40),
                children: [
                  if (error != null) ...[
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: p.signalRed.withValues(alpha: 0.10),
                        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                        border: Border.all(
                          color: p.signalRed.withValues(alpha: 0.28),
                        ),
                      ),
                      child: Row(
                        children: [
                          StatusDot(color: p.signalRed, size: 7),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              error,
                              style: TextStyle(fontSize: 12.5, color: p.signalRed),
                            ),
                          ),
                          LinearButton(
                            label: 'Retry',
                            variant: LinearButtonVariant.ghost,
                            compact: true,
                            onPressed: () => store.refreshHealth(),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 16),
                  ],

                  if (loading && health == null) ...[
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: 72),
                      child: Center(child: CircularProgressIndicator()),
                    ),
                  ] else if (health == null) ...[
                    const SizedBox(height: 64),
                    Text(
                      'No health data yet',
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 6),
                    Text(
                      'Pull down to load metrics from your Hub.',
                      textAlign: TextAlign.center,
                      style: TextStyle(fontSize: 13, color: p.textSecondary),
                    ),
                  ] else ...[
                    // 1. 30-day KPI Strip
                    LinearSectionHeader(
                      title: 'Last ${health.summary.windowDays} days',
                      count: health.summary.n,
                      trailing: Text(
                        health.summary.enough
                            ? '${health.summary.total} total'
                            : 'Need 20+ for trends',
                        style: TextStyle(fontSize: 11.5, color: p.textTertiary),
                      ),
                    ),
                    if (health.summary.strip.isNotEmpty)
                      LayoutBuilder(
                        builder: (context, constraints) {
                          final cols = constraints.maxWidth > 540 ? 3 : 2;
                          const gap = 8.0;
                          final tileWidth =
                              (constraints.maxWidth - gap * (cols - 1)) / cols;
                          return Wrap(
                            spacing: gap,
                            runSpacing: gap,
                            children: health.summary.strip.map((m) {
                              return SizedBox(
                                width: tileWidth,
                                child: _KpiCard(metric: m),
                              );
                            }).toList(),
                          );
                        },
                      ),

                    // 2. Precheck A/B Scoreboard
                    const SizedBox(height: 26),
                    LinearSectionHeader(
                      title: 'Precheck A/B',
                      count: health.precheckAb.methods.totalRuns,
                    ),
                    _PrecheckAbSection(
                      ab: health.precheckAb,
                      surface: _surface,
                      kind: _kind,
                      onSurfaceChanged: (v) => setState(() => _surface = v),
                      onKindChanged: (v) => setState(() => _kind = v),
                      formatDuration: _formatDuration,
                      formatPct: _formatPct,
                    ),

                    // 3. Proposals
                    if (proposals.isNotEmpty) ...[
                      const SizedBox(height: 26),
                      LinearSectionHeader(
                        title: 'Proposals',
                        count: proposals.length,
                      ),
                      LinearGroup(
                        children: proposals.map((prop) {
                          final statusColor = prop.status == 'approved'
                              ? p.signalGreen
                              : prop.status == 'rejected'
                                  ? p.signalRed
                                  : p.signalAmber;
                          return Padding(
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    StatusDot(color: statusColor, size: 7),
                                    const SizedBox(width: 8),
                                    Expanded(
                                      child: Text(
                                        prop.title,
                                        style: TextStyle(
                                          fontSize: 14,
                                          fontWeight: FontWeight.w600,
                                          color: p.textPrimary,
                                        ),
                                      ),
                                    ),
                                    Text(
                                      prop.status.replaceAll('_', ' '),
                                      style: TextStyle(
                                        fontSize: 11.5,
                                        color: statusColor,
                                        fontWeight: FontWeight.w500,
                                      ),
                                    ),
                                  ],
                                ),
                                if (prop.why.isNotEmpty) ...[
                                  const SizedBox(height: 6),
                                  Text(
                                    prop.why,
                                    style: TextStyle(
                                      fontSize: 13,
                                      height: 1.4,
                                      color: p.textSecondary,
                                    ),
                                  ),
                                ],
                                if (prop.target != null) ...[
                                  const SizedBox(height: 4),
                                  Text(
                                    prop.target!,
                                    style: TextStyle(
                                      fontFamily: FleetTheme.monoFont,
                                      fontSize: 11.5,
                                      color: p.textTertiary,
                                    ),
                                  ),
                                ],
                                if (prop.isNeedsReview) ...[
                                  const SizedBox(height: 10),
                                  Row(
                                    children: [
                                      LinearButton(
                                        label: 'Approve',
                                        compact: true,
                                        onPressed: store.actionBusy
                                            ? null
                                            : () => _decideProposal(
                                                  prop,
                                                  'approved',
                                                ),
                                      ),
                                      const SizedBox(width: 8),
                                      LinearButton(
                                        label: 'Reject',
                                        variant: LinearButtonVariant.destructive,
                                        compact: true,
                                        onPressed: store.actionBusy
                                            ? null
                                            : () => _decideProposal(
                                                  prop,
                                                  'rejected',
                                                ),
                                      ),
                                    ],
                                  ),
                                ],
                              ],
                            ),
                          );
                        }).toList(),
                      ),
                    ],

                    // 4. Failures & Disagreements
                    if (health.summary.failures.isNotEmpty) ...[
                      const SizedBox(height: 26),
                      LinearSectionHeader(
                        title: 'Failures & Disagreements',
                        count: health.summary.failures.length,
                      ),
                      LinearGroup(
                        children: health.summary.failures.map((f) {
                          return Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 11,
                            ),
                            child: Row(
                              children: [
                                StatusDot(color: p.signalRed, size: 6.5),
                                const SizedBox(width: 10),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        '${f.station} · ${f.cause}',
                                        style: TextStyle(
                                          fontSize: 13,
                                          fontWeight: FontWeight.w500,
                                          color: p.textPrimary,
                                        ),
                                      ),
                                      if (f.lastTicket != null)
                                        Text(
                                          'Latest: ${f.lastTicket}',
                                          style: TextStyle(
                                            fontSize: 11.5,
                                            color: p.textTertiary,
                                          ),
                                        ),
                                    ],
                                  ),
                                ),
                                Text(
                                  '${f.count}×',
                                  style: TextStyle(
                                    fontFamily: FleetTheme.monoFont,
                                    fontSize: 12.5,
                                    fontWeight: FontWeight.w600,
                                    color: p.textSecondary,
                                  ),
                                ),
                              ],
                            ),
                          );
                        }).toList(),
                      ),
                    ],

                    // 5. Evals
                    if (health.evals.isNotEmpty) ...[
                      const SizedBox(height: 26),
                      LinearSectionHeader(
                        title: 'Evals',
                        count: health.evals.length,
                      ),
                      LinearGroup(
                        children: health.evals.map((suite) {
                          final latest = suite.latest;
                          final pct = latest?.pct ?? 0;
                          final color = pct >= 90
                              ? p.signalGreen
                              : pct >= 70
                                  ? p.signalAmber
                                  : p.signalRed;
                          return Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 12,
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        suite.name,
                                        style: TextStyle(
                                          fontSize: 13.5,
                                          fontWeight: FontWeight.w500,
                                          color: p.textPrimary,
                                        ),
                                      ),
                                    ),
                                    if (latest != null)
                                      Text(
                                        '${latest.passed}/${latest.total} · ${latest.pct.round()}%',
                                        style: TextStyle(
                                          fontFamily: FleetTheme.monoFont,
                                          fontSize: 12,
                                          fontWeight: FontWeight.w600,
                                          color: color,
                                        ),
                                      ),
                                  ],
                                ),
                                if (latest != null) ...[
                                  const SizedBox(height: 7),
                                  ClipRRect(
                                    borderRadius: BorderRadius.circular(2),
                                    child: LinearProgressIndicator(
                                      value: (pct / 100).clamp(0.0, 1.0),
                                      minHeight: 4,
                                      backgroundColor: p.surfaceRecessed,
                                      valueColor: AlwaysStoppedAnimation(color),
                                    ),
                                  ),
                                ],
                              ],
                            ),
                          );
                        }).toList(),
                      ),
                    ],

                    // 6. Recent Merge Log
                    if (health.lines.isNotEmpty) ...[
                      const SizedBox(height: 26),
                      LinearSectionHeader(
                        title: 'Merge Log',
                        count: health.lines.length,
                      ),
                      LinearGroup(
                        children: (_showAllMerges
                                ? health.lines
                                : health.lines.take(8))
                            .map((line) {
                          final age = formatIsoAge(line.mergedAt ?? line.at);
                          final meta = <String>[
                            if (line.prNumber != null) '#${line.prNumber}',
                            if (line.precheckMethod != null)
                              line.precheckMethod!,
                            if (line.precheckGate != null) line.precheckGate!,
                            if (line.greptile != null) 'G:${line.greptile}',
                            if (line.reviewFixRounds != null)
                              '${line.reviewFixRounds}r',
                          ];
                          final dotColor = line.reverted
                              ? p.signalRed
                              : (line.precheckGate == null ||
                                      line.precheckGate == 'GREEN' ||
                                      line.precheckGate == 'skipped')
                                  ? p.signalGreen
                                  : p.signalAmber;
                          return Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 11,
                            ),
                            child: Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Padding(
                                  padding: const EdgeInsets.only(top: 5),
                                  child: StatusDot(color: dotColor, size: 7),
                                ),
                                const SizedBox(width: 10),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Row(
                                        children: [
                                          Text(
                                            line.displayLabel,
                                            style: TextStyle(
                                              fontFamily: FleetTheme.monoFont,
                                              fontSize: 12.5,
                                              fontWeight: FontWeight.w600,
                                              color: p.textPrimary,
                                            ),
                                          ),
                                          if (age != null) ...[
                                            const Spacer(),
                                            Text(
                                              age,
                                              style: TextStyle(
                                                fontSize: 11.5,
                                                color: p.textTertiary,
                                              ),
                                            ),
                                          ],
                                        ],
                                      ),
                                      if (line.missionTitle != null) ...[
                                        const SizedBox(height: 2),
                                        Text(
                                          line.missionTitle!,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 13,
                                            color: p.textSecondary,
                                          ),
                                        ),
                                      ],
                                      if (meta.isNotEmpty) ...[
                                        const SizedBox(height: 3),
                                        Text(
                                          meta.join(' · '),
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontFamily: FleetTheme.monoFont,
                                            fontSize: 11,
                                            color: p.textTertiary,
                                          ),
                                        ),
                                      ],
                                    ],
                                  ),
                                ),
                              ],
                            ),
                          );
                        }).toList(),
                      ),
                      if (!_showAllMerges && health.lines.length > 8) ...[
                        const SizedBox(height: 8),
                        LinearButton(
                          label: 'Show all ${health.lines.length} merges',
                          variant: LinearButtonVariant.secondary,
                          compact: true,
                          expand: true,
                          onPressed: () =>
                              setState(() => _showAllMerges = true),
                        ),
                      ],
                    ],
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

class _KpiCard extends StatelessWidget {
  const _KpiCard({required this.metric});

  final HealthStripMetric metric;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            metric.label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(fontSize: 11.5, color: p.textSecondary),
          ),
          const SizedBox(height: 6),
          Text(
            metric.formattedValue,
            style: TextStyle(
              fontSize: 20,
              fontWeight: FontWeight.w600,
              letterSpacing: -0.5,
              color: p.textPrimary,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
          const SizedBox(height: 3),
          Text(
            metric.detail,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(fontSize: 11, color: p.textTertiary),
          ),
          if (metric.series.length >= 2) ...[
            const SizedBox(height: 8),
            _MiniSparkline(values: metric.series),
          ],
        ],
      ),
    );
  }
}

class _MiniSparkline extends StatelessWidget {
  const _MiniSparkline({required this.values});

  final List<double> values;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final maxVal = values.fold<double>(0, (a, b) => b > a ? b : a);
    final denom = maxVal <= 0 ? 1.0 : maxVal;
    return SizedBox(
      height: 16,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          for (var i = 0; i < values.length; i++) ...[
            if (i > 0) const SizedBox(width: 2),
            Expanded(
              child: FractionallySizedBox(
                alignment: Alignment.bottomCenter,
                heightFactor: (values[i] / denom).clamp(0.15, 1.0),
                child: Container(
                  decoration: BoxDecoration(
                    color: p.textTertiary.withValues(alpha: 0.45),
                    borderRadius: BorderRadius.circular(1.5),
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _PrecheckAbSection extends StatelessWidget {
  const _PrecheckAbSection({
    required this.ab,
    required this.surface,
    required this.kind,
    required this.onSurfaceChanged,
    required this.onKindChanged,
    required this.formatDuration,
    required this.formatPct,
  });

  final PrecheckAbSummary ab;
  final String surface;
  final String kind;
  final ValueChanged<String> onSurfaceChanged;
  final ValueChanged<String> onKindChanged;
  final String Function(double?) formatDuration;
  final String Function(num?) formatPct;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final pair = ab.forFilter(surface, kind);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // Surface & Kind filters
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              for (final s in const ['all', 'field', 'web', 'both'])
                _FilterChip(
                  label: s == 'all' ? 'All surfaces' : s,
                  selected: surface == s,
                  onTap: () => onSurfaceChanged(s),
                ),
              const SizedBox(width: 8),
              for (final k in const ['all', 'bug', 'feature'])
                _FilterChip(
                  label: k == 'all' ? 'All kinds' : k,
                  selected: kind == k,
                  onTap: () => onKindChanged(k),
                ),
            ],
          ),
        ),
        const SizedBox(height: 10),
        if (pair.totalRuns == 0)
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: p.surface,
              borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
              border: Border.all(color: p.border),
            ),
            child: Text(
              'No Precheck A/B runs match this filter yet.',
              style: TextStyle(fontSize: 13, color: p.textTertiary),
            ),
          )
        else
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: _MethodScoreCard(
                  name: 'autogate',
                  stats: pair.autogate,
                  formatDuration: formatDuration,
                  formatPct: formatPct,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: _MethodScoreCard(
                  name: 'wb-ai-check',
                  stats: pair.wbAiCheck,
                  formatDuration: formatDuration,
                  formatPct: formatPct,
                ),
              ),
            ],
          ),
      ],
    );
  }
}

class _FilterChip extends StatelessWidget {
  const _FilterChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Padding(
      padding: const EdgeInsets.only(right: 6),
      child: GestureDetector(
        onTap: () {
          HapticFeedback.selectionClick();
          onTap();
        },
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
          decoration: BoxDecoration(
            color: selected ? p.surfaceRaised : Colors.transparent,
            borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
            border: Border.all(color: selected ? p.border : p.borderSubtle),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 11.5,
              fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
              color: selected ? p.textPrimary : p.textSecondary,
            ),
          ),
        ),
      ),
    );
  }
}

class _MethodScoreCard extends StatelessWidget {
  const _MethodScoreCard({
    required this.name,
    required this.stats,
    required this.formatDuration,
    required this.formatPct,
  });

  final String name;
  final PrecheckMethodStats stats;
  final String Function(double?) formatDuration;
  final String Function(num?) formatPct;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  name,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: FleetTheme.monoFont,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w600,
                    color: p.textPrimary,
                  ),
                ),
              ),
              Text(
                '${stats.runs} runs',
                style: TextStyle(fontSize: 11, color: p.textTertiary),
              ),
            ],
          ),
          const SizedBox(height: 10),
          _StatLine(label: 'Green', value: formatPct(stats.greenRate)),
          _StatLine(
            label: 'Duration',
            value: formatDuration(stats.medianDurationSec),
          ),
          _StatLine(label: 'Bugs', value: '${stats.bugsFound}'),
          _StatLine(
            label: 'Bugs/hr',
            value: stats.bugsPerHour != null ? '${stats.bugsPerHour}' : '—',
          ),
          _StatLine(label: 'UI defects', value: '${stats.uiDefectsFound}'),
          _StatLine(label: 'False pos', value: '${stats.falsePositives}'),
          _StatLine(
            label: 'Coverage',
            value: formatPct(stats.medianCoveragePct),
          ),
          _StatLine(
            label: 'QA escapes',
            value: stats.qaEscapes != null ? '${stats.qaEscapes}' : '—',
          ),
        ],
      ),
    );
  }
}

class _StatLine extends StatelessWidget {
  const _StatLine({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(
        children: [
          Expanded(
            child: Text(
              label,
              style: TextStyle(fontSize: 11.5, color: p.textTertiary),
            ),
          ),
          Text(
            value,
            style: TextStyle(
              fontFamily: FleetTheme.monoFont,
              fontSize: 12,
              fontWeight: FontWeight.w500,
              color: p.textPrimary,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
        ],
      ),
    );
  }
}
