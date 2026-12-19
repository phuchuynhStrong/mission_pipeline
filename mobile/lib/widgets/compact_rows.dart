import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../screens/escalation_review_screen.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import 'linear_primitives.dart';
import 'status_badges.dart';
import 'visual_options.dart';

/// Finds the first open/claimable escalation matching [mission], if any.
EscalationItem? findOpenEscalationForMission(
  FleetState state,
  MissionSummary mission,
) {
  for (final item in state.items) {
    if (!item.isClaimable) continue;
    final idMatch =
        item.missionId != null &&
        item.missionId == mission.id &&
        (item.missionSlug == null || item.missionSlug == mission.repoSlug);
    if (idMatch) return item;
    final ticketMatch =
        item.missionTicket != null &&
        mission.ticket != null &&
        item.missionTicket == mission.ticket;
    if (ticketMatch) return item;
  }
  return null;
}

const _postPrStages = <String>['precheck', 'ui_review', 'handoff', 'qa'];

bool hasActivePostPrStage(MissionSummary mission) {
  for (final st in _postPrStages) {
    if (mission.stagesSummary[st]?.status == 'active') return true;
  }
  return false;
}

/// Resolves whether [mission] is awaiting an operator command without an open
/// Inbox escalation. Uses the server-provided [MissionSummary.awaitingCommand]
/// when present, and falls back to the identical client-side rules for older
/// bridge/hub payloads.
AwaitingCommandInfo? resolveAwaitingCommand(
  FleetState state,
  MissionSummary mission,
) {
  if (mission.terminal || mission.merged) return null;
  if (mission.hasAwaitingCommandField || mission.awaitingCommand != null) {
    return mission.awaitingCommand;
  }
  if (findOpenEscalationForMission(state, mission) != null) return null;

  final hasLiveWorker = state.workers.any(
    (w) => w.missionId == mission.id && w.isLive,
  );
  final hasPr = mission.prNumber != null && mission.prNumber! > 0;
  final note = mission.note?.trim();

  if (mission.stage == 'ready' &&
      hasPr &&
      !mission.waiting &&
      !hasActivePostPrStage(mission) &&
      !hasLiveWorker) {
    return AwaitingCommandInfo(
      kind: 'merge',
      label: 'Ready to merge',
      canMerge: true,
      reason: (note != null && note.isNotEmpty)
          ? note
          : 'PR #${mission.prNumber} open · merge when you like',
    );
  }
  if (mission.stage == 'pr' && hasPr && !mission.waiting && !hasLiveWorker) {
    return AwaitingCommandInfo(
      kind: 'pr_idle',
      label: 'PR idle',
      canMerge: true,
      reason: (note != null && note.isNotEmpty)
          ? note
          : 'PR #${mission.prNumber} open · no active agent',
    );
  }
  if (mission.waiting) {
    final att = mission.attention?.trim();
    return AwaitingCommandInfo(
      kind: 'attention',
      label: 'Waiting for you',
      canMerge: hasPr && (mission.stage == 'ready' || mission.stage == 'pr'),
      reason: (att != null && att.isNotEmpty)
          ? att
          : ((note != null && note.isNotEmpty)
              ? note
              : 'Waiting for your input'),
    );
  }
  return null;
}

/// Reusable confirmation dialog for merging a mission's PR from Inbox,
/// Missions, or Mission Detail.
Future<bool> showMergeMissionDialog(
  BuildContext context,
  FleetStore store,
  MissionSummary mission, {
  String initialMethod = 'squash',
}) async {
  var selectedMethod = initialMethod;
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setDialogState) => AlertDialog(
        title: Text('Merge PR #${mission.prNumber ?? ''}'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${mission.ticketLabel} · ${mission.displayTitle}',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
            ),
            const SizedBox(height: 10),
            const Text('Choose merge method and run Finish:'),
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
              initialValue: selectedMethod,
              decoration: const InputDecoration(isDense: true),
              items: const [
                DropdownMenuItem(value: 'squash', child: Text('Squash & merge')),
                DropdownMenuItem(
                  value: 'merge',
                  child: Text('Create merge commit'),
                ),
                DropdownMenuItem(value: 'rebase', child: Text('Rebase & merge')),
              ],
              onChanged: (v) {
                if (v != null) setDialogState(() => selectedMethod = v);
              },
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: Key('confirm_merge_btn_${mission.id}'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Confirm merge'),
          ),
        ],
      ),
    ),
  );
  if (confirmed != true || !context.mounted) return false;
  HapticFeedback.mediumImpact();
  try {
    await store.missionAction(
      mission.repoSlug,
      mission.id,
      action: 'merge',
      method: selectedMethod,
      machineId: mission.machineId,
    );
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Merge PR #${mission.prNumber ?? ''} requested ($selectedMethod)',
          ),
        ),
      );
    }
    return true;
  } catch (e) {
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Merge failed: $e')),
      );
    }
    return false;
  }
}

/// Compact 1-line live pulse strip summarizing what needs attention vs. what
/// is actively running. Adapts cleanly down to 320px viewports via Wrap.
class OperatorPulseStrip extends StatelessWidget {
  const OperatorPulseStrip({
    super.key,
    required this.sseConnected,
    required this.waitingCount,
    required this.runningCount,
    required this.queuedCount,
    this.readyCount = 0,
    this.onTapReady,
    this.onTapRunning,
  });

  final bool sseConnected;
  final int waitingCount;
  final int runningCount;
  final int queuedCount;
  final int readyCount;
  final VoidCallback? onTapReady;
  final VoidCallback? onTapRunning;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.border),
      ),
      child: Wrap(
        spacing: 14,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              StatusDot(
                color: sseConnected ? p.signalGreen : p.signalAmber,
                size: 6.5,
                glow: sseConnected,
              ),
              const SizedBox(width: 6),
              Text(
                sseConnected ? 'Live' : 'Syncing',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w500,
                  color: p.textSecondary,
                ),
              ),
            ],
          ),
          _PulseMetric(
            count: waitingCount,
            label: 'waiting',
            color: waitingCount > 0 ? p.signalAmber : p.textTertiary,
            emphasized: waitingCount > 0,
          ),
          if (readyCount > 0)
            GestureDetector(
              onTap: onTapReady,
              behavior: HitTestBehavior.opaque,
              child: _PulseMetric(
                count: readyCount,
                label: 'ready',
                color: p.signalGreen,
                emphasized: true,
              ),
            ),
          GestureDetector(
            onTap: onTapRunning,
            behavior: HitTestBehavior.opaque,
            child: _PulseMetric(
              count: runningCount,
              label: 'running',
              color: runningCount > 0 ? p.signalViolet : p.textTertiary,
              emphasized: runningCount > 0,
            ),
          ),
          if (queuedCount > 0)
            _PulseMetric(
              count: queuedCount,
              label: 'queued',
              color: p.textSecondary,
              emphasized: false,
            ),
        ],
      ),
    );
  }
}

class _PulseMetric extends StatelessWidget {
  const _PulseMetric({
    required this.count,
    required this.label,
    required this.color,
    required this.emphasized,
  });

  final int count;
  final String label;
  final Color color;
  final bool emphasized;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          '$count',
          style: TextStyle(
            fontSize: 12.5,
            fontWeight: FontWeight.w600,
            color: emphasized ? color : p.textTertiary,
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
        const SizedBox(width: 4),
        Text(
          label,
          style: TextStyle(
            fontSize: 12,
            color: emphasized ? p.textSecondary : p.textTertiary,
          ),
        ),
      ],
    );
  }
}

/// High-density 2-line mission row for scanning active work at a glance.
/// Adapts between compact mobile widths and wide desktop rows.
class CompactMissionRow extends StatelessWidget {
  const CompactMissionRow({
    super.key,
    required this.mission,
    required this.onTap,
    this.onAnswer,
    this.awaitingCommand,
    this.onMerge,
    this.wide = false,
  });

  final MissionSummary mission;
  final VoidCallback onTap;
  final VoidCallback? onAnswer;
  final AwaitingCommandInfo? awaitingCommand;
  final VoidCallback? onMerge;
  final bool wide;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final updatedAge = formatIsoAge(mission.updated);
    final cmd = awaitingCommand;
    final dotColor = cmd != null
        ? (cmd.isMergeReady ? p.signalGreen : p.signalAmber)
        : stageStatusColor(
            mission.stage,
            mission.status,
            waiting: mission.waiting,
            palette: p,
          );

    final metaParts = <String>[
      mission.repoSlug,
      if (mission.machineName != null) mission.machineName!,
      if (mission.prNumber != null) 'PR #${mission.prNumber}',
      if (mission.greptile != null && mission.greptile!.isNotEmpty)
        'G ${mission.greptile}',
      if (mission.autopilot) 'Auto',
    ];

    return InkWell(
      key: Key('mission_card_${mission.id}'),
      onTap: onTap,
      child: Padding(
        padding: EdgeInsets.symmetric(
          horizontal: wide ? 16 : 13,
          vertical: 10,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Line 1: dot + ticket + title + optional Answer/Merge action + stage + age
            Row(
              children: [
                StatusDot(
                  color: dotColor,
                  size: 7,
                  glow: mission.waiting || cmd != null,
                ),
                const SizedBox(width: 8),
                Text(
                  mission.ticketLabel,
                  style: TextStyle(
                    fontSize: 11.5,
                    fontFamily: FleetTheme.monoFont,
                    fontWeight: FontWeight.w500,
                    color: p.textSecondary,
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    mission.displayTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 13.5,
                      fontWeight: FontWeight.w500,
                      letterSpacing: -0.15,
                      color: p.textPrimary,
                    ),
                  ),
                ),
                if (mission.waiting && onAnswer != null) ...[
                  const SizedBox(width: 8),
                  GestureDetector(
                    onTap: onAnswer,
                    child: Container(
                      key: Key('mission_quick_answer_${mission.id}'),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 3,
                      ),
                      decoration: BoxDecoration(
                        color: p.signalAmber.withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
                        border: Border.all(
                          color: p.signalAmber.withValues(alpha: 0.32),
                        ),
                      ),
                      child: Text(
                        'Answer',
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                          color: p.signalAmber,
                        ),
                      ),
                    ),
                  ),
                ] else if (cmd != null) ...[
                  const SizedBox(width: 8),
                  Container(
                    key: Key('mission_cmd_badge_${mission.id}'),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 7,
                      vertical: 2.5,
                    ),
                    decoration: BoxDecoration(
                      color: (cmd.isMergeReady ? p.signalGreen : p.signalAmber)
                          .withValues(alpha: 0.12),
                      borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
                      border: Border.all(
                        color: (cmd.isMergeReady ? p.signalGreen : p.signalAmber)
                            .withValues(alpha: 0.32),
                      ),
                    ),
                    child: Text(
                      cmd.label,
                      style: TextStyle(
                        fontSize: 10.5,
                        fontWeight: FontWeight.w600,
                        color: cmd.isMergeReady ? p.signalGreen : p.signalAmber,
                      ),
                    ),
                  ),
                  if (cmd.canMerge && onMerge != null) ...[
                    const SizedBox(width: 6),
                    GestureDetector(
                      onTap: onMerge,
                      child: Container(
                        key: Key('mission_quick_merge_${mission.id}'),
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: p.signalGreen.withValues(alpha: 0.16),
                          borderRadius:
                              BorderRadius.circular(FleetTheme.radiusSm),
                          border: Border.all(
                            color: p.signalGreen.withValues(alpha: 0.42),
                          ),
                        ),
                        child: Text(
                          'Merge',
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: p.signalGreen,
                          ),
                        ),
                      ),
                    ),
                  ],
                ] else if (mission.stage != null) ...[
                  const SizedBox(width: 8),
                  Text(
                    mission.waiting
                        ? 'waiting'
                        : (mission.stage == 'ready' &&
                                hasActivePostPrStage(mission)
                            ? 'ready · checks'
                            : mission.stage!),
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w500,
                      color: mission.waiting ? p.signalAmber : p.textTertiary,
                    ),
                  ),
                ],
                if (updatedAge != null) ...[
                  const SizedBox(width: 8),
                  Text(
                    updatedAge,
                    style: TextStyle(
                      fontSize: 11.5,
                      color: p.textTertiary,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                ],
              ],
            ),
            const SizedBox(height: 6),
            // Line 2: segmented stage progress + quiet metadata
            Row(
              children: [
                const SizedBox(width: 15),
                if (mission.stagesOrder.isNotEmpty) ...[
                  Expanded(
                    flex: wide ? 5 : 4,
                    child: StageProgressBar(
                      stagesOrder: mission.stagesOrder,
                      stagesSummary: mission.stagesSummary,
                      currentStage: mission.stage,
                      waiting: mission.waiting,
                    ),
                  ),
                  const SizedBox(width: 12),
                ],
                Expanded(
                  flex: wide ? 6 : 5,
                  child: Text(
                    metaParts.join(' · '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    textAlign: mission.stagesOrder.isNotEmpty
                        ? TextAlign.right
                        : TextAlign.left,
                    style: TextStyle(
                      fontSize: 11.5,
                      color: p.textTertiary,
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// High-density 2-line interactive epic row with merged progress bar,
/// waits/status indicators, and responsive truncation for narrow phones.
class CompactEpicRow extends StatelessWidget {
  const CompactEpicRow({
    super.key,
    required this.epic,
    required this.onTap,
    this.wide = false,
  });

  final EpicSummary epic;
  final VoidCallback onTap;
  final bool wide;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final updatedAge = formatIsoAge(epic.updated);
    final statusColor = stageStatusColor(
      epic.stage ?? epic.status,
      epic.status,
      palette: p,
    );
    final total = epic.totalChildren;
    final hasProgress = total > 0;

    final metaParts = <String>[
      epic.repoSlug,
      if (hasProgress) '${epic.merged}/$total merged',
      if (epic.waits > 0) '${epic.waits} waits',
      if (epic.autopilot) 'Auto',
      if (epic.machineName != null) epic.machineName!,
    ];

    final statusLabel = epic.status ?? epic.stage;

    return InkWell(
      key: Key('epic_card_${epic.id}'),
      onTap: onTap,
      child: Padding(
        padding: EdgeInsets.symmetric(
          horizontal: wide ? 16 : 13,
          vertical: 10,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Line 1: layers icon + ticket/id + title + status + age + chevron
            Row(
              children: [
                Icon(
                  Icons.layers_rounded,
                  size: 14,
                  color: statusColor,
                ),
                const SizedBox(width: 7),
                Text(
                  epic.ticket ?? epic.id,
                  style: TextStyle(
                    fontSize: 11.5,
                    fontFamily: FleetTheme.monoFont,
                    fontWeight: FontWeight.w500,
                    color: p.textSecondary,
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    epic.displayTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 13.5,
                      fontWeight: FontWeight.w500,
                      letterSpacing: -0.15,
                      color: p.textPrimary,
                    ),
                  ),
                ),
                if (statusLabel != null && statusLabel.isNotEmpty) ...[
                  const SizedBox(width: 8),
                  Text(
                    statusLabel,
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w500,
                      color: epic.waits > 0 ? p.signalAmber : p.textTertiary,
                    ),
                  ),
                ],
                if (updatedAge != null) ...[
                  const SizedBox(width: 8),
                  Text(
                    updatedAge,
                    style: TextStyle(
                      fontSize: 11.5,
                      color: p.textTertiary,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                ],
                const SizedBox(width: 4),
                Icon(
                  Icons.chevron_right_rounded,
                  size: 15,
                  color: p.textTertiary,
                ),
              ],
            ),
            const SizedBox(height: 6),
            // Line 2: whisper-thin merged progress bar + responsive metadata
            Row(
              children: [
                const SizedBox(width: 21),
                if (hasProgress) ...[
                  Expanded(
                    flex: wide ? 4 : 3,
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(999),
                      child: SizedBox(
                        height: 3,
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
                  ),
                  const SizedBox(width: 12),
                ],
                Expanded(
                  flex: wide ? 7 : 6,
                  child: Text(
                    metaParts.join(' · '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    textAlign: hasProgress ? TextAlign.right : TextAlign.left,
                    style: TextStyle(
                      fontSize: 11.5,
                      color: p.textTertiary,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Compact escalation triage item:
/// - Collapsed by default: metadata + 2-line question + 1-tap recommended
///   approve button + "Options" toggle.
/// - Expanded on tap: full selectable options, custom reply input, Discuss,
///   Close, and Detail artifact viewer.
class CompactEscalationCard extends StatefulWidget {
  const CompactEscalationCard({
    super.key,
    required this.item,
    required this.store,
    this.initiallyExpanded = false,
    this.onAnswered,
    this.highlightBorder = false,
  });

  final EscalationItem item;
  final FleetStore store;
  final bool initiallyExpanded;
  final VoidCallback? onAnswered;
  final bool highlightBorder;

  @override
  State<CompactEscalationCard> createState() => _CompactEscalationCardState();
}

class _CompactEscalationCardState extends State<CompactEscalationCard> {
  final _replyController = TextEditingController();
  late bool _expanded;
  String? _selectedOption;
  bool _showCustomInput = false;

  @override
  void initState() {
    super.initState();
    _expanded = widget.initiallyExpanded;
    if (widget.item.recommendation != null &&
        widget.item.options.contains(widget.item.recommendation)) {
      _selectedOption = widget.item.recommendation;
    } else if (widget.item.options.isNotEmpty) {
      _selectedOption = widget.item.options.first;
    }
  }

  @override
  void didUpdateWidget(covariant CompactEscalationCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.item.id != widget.item.id) {
      _replyController.clear();
      _showCustomInput = false;
      if (widget.item.recommendation != null &&
          widget.item.options.contains(widget.item.recommendation)) {
        _selectedOption = widget.item.recommendation;
      } else if (widget.item.options.isNotEmpty) {
        _selectedOption = widget.item.options.first;
      } else {
        _selectedOption = null;
      }
    }
  }

  @override
  void dispose() {
    _replyController.dispose();
    super.dispose();
  }

  Future<void> _sendAnswer(String text) async {
    final trimmed = text.trim();
    final drafts = widget.store.draftAnnotationsFor(widget.item.id);
    if (trimmed.isEmpty && drafts.isEmpty) {
      setState(() {
        _expanded = true;
        _showCustomInput = true;
      });
      return;
    }
    HapticFeedback.mediumImpact();
    try {
      await widget.store.answerEscalation(
        widget.item.id,
        trimmed,
        machineId: widget.item.machineId,
        annotations: drafts,
      );
      if (mounted) {
        _replyController.clear();
        setState(() => _showCustomInput = false);
        widget.onAnswered?.call();
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              drafts.isNotEmpty
                  ? 'Answer + ${drafts.length} annotation(s) sent'
                  : 'Answer sent to coordinator',
            ),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to answer: $e')),
        );
      }
    }
  }

  Future<void> _openDiscussDialog() async {
    final ctrl = TextEditingController();
    final text = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Discuss'),
        content: TextField(
          controller: ctrl,
          maxLines: 3,
          autofocus: true,
          decoration: const InputDecoration(
            hintText: 'Ask a follow-up question without closing...',
          ),
        ),
        actions: [
          LinearButton(
            label: 'Cancel',
            variant: LinearButtonVariant.ghost,
            compact: true,
            onPressed: () => Navigator.pop(ctx),
          ),
          LinearButton(
            label: 'Send',
            compact: true,
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (text == null || text.isEmpty) return;
    HapticFeedback.lightImpact();
    try {
      await widget.store.discussEscalation(
        widget.item.id,
        text,
        machineId: widget.item.machineId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Discussion message sent')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Discuss failed: $e')),
        );
      }
    }
  }

  Future<void> _openCloseDialog() async {
    final ctrl = TextEditingController();
    final reason = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Close Escalation'),
        content: TextField(
          controller: ctrl,
          decoration: const InputDecoration(hintText: 'Reason (optional)'),
        ),
        actions: [
          LinearButton(
            label: 'Cancel',
            variant: LinearButtonVariant.ghost,
            compact: true,
            onPressed: () => Navigator.pop(ctx),
          ),
          LinearButton(
            label: 'Close',
            compact: true,
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (reason == null) return;
    HapticFeedback.lightImpact();
    try {
      await widget.store.closeEscalation(
        widget.item.id,
        reason: reason.isEmpty ? null : reason,
        machineId: widget.item.machineId,
      );
      if (mounted) {
        widget.onAnswered?.call();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Escalation closed')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Close failed: $e')),
        );
      }
    }
  }

  void _openDetail() {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => EscalationReviewScreen(
          store: widget.store,
          item: widget.item,
        ),
      ),
    );
  }

  String _primaryActionLabel(String pendingAnswer, int draftCount) {
    if (_replyController.text.trim().isNotEmpty) {
      return draftCount > 0 ? 'Send (+$draftCount)' : 'Send';
    }
    if (pendingAnswer.isEmpty) {
      return draftCount > 0 ? 'Send (+$draftCount)' : 'Reply';
    }
    final base = pendingAnswer.length <= 18
        ? pendingAnswer
        : '${pendingAnswer.substring(0, 17)}…';
    return draftCount > 0 ? '$base (+$draftCount)' : base;
  }

  @override
  Widget build(BuildContext context) {
    final item = widget.item;
    final p = FleetPalette.of(context);
    final waitAge = formatIsoAge(item.created);
    final drafts = widget.store.draftAnnotationsFor(item.id);
    final pendingAnswer = _replyController.text.trim().isNotEmpty
        ? _replyController.text.trim()
        : (_selectedOption ?? item.recommendation ?? '');

    final metaParts = <String>[
      item.station.replaceAll('_', ' '),
      if (item.missionTicket != null)
        item.missionTicket!
      else if (item.isMissionless)
        (item.title ?? 'Coordinator'),
      if (item.machineName != null) item.machineName!,
    ];

    final dotColor = !item.isClaimable
        ? p.signalGreen
        : item.status == 'delivery_failed'
            ? p.signalRed
            : p.signalAmber;

    final isRecSelected =
        item.recommendation != null &&
        item.recommendation!.isNotEmpty &&
        _replyController.text.trim().isEmpty &&
        pendingAnswer == item.recommendation;

    return AnimatedSize(
      duration: const Duration(milliseconds: 180),
      curve: Curves.easeOutCubic,
      alignment: Alignment.topCenter,
      child: Container(
        decoration: widget.highlightBorder
            ? BoxDecoration(
                color: p.surface,
                borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                border: Border.all(
                  color: dotColor.withValues(alpha: 0.35),
                ),
              )
            : null,
        padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 11),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Tap header/question to toggle expand
            GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () {
                HapticFeedback.selectionClick();
                setState(() => _expanded = !_expanded);
              },
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      StatusDot(
                        color: dotColor,
                        size: 7,
                        glow: item.isClaimable,
                      ),
                      if (item.pinned) ...[
                        const SizedBox(width: 4),
                        Icon(
                          Icons.push_pin_rounded,
                          key: Key('pinned_badge_${item.id}'),
                          size: 13,
                          color: p.signalAmber,
                        ),
                      ],
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          metaParts.join(' · '),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 11.5,
                            fontWeight: FontWeight.w500,
                            color: p.textSecondary,
                          ),
                        ),
                      ),
                      if (item.isOnHold) ...[
                        const SizedBox(width: 6),
                        Container(
                          key: Key('on_hold_badge_${item.id}'),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 6,
                            vertical: 1.5,
                          ),
                          decoration: BoxDecoration(
                            color: p.surfaceRaised,
                            borderRadius: BorderRadius.circular(999),
                            border: Border.all(color: p.border),
                          ),
                          child: Text(
                            'On Hold',
                            style: TextStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w600,
                              color: p.textTertiary,
                            ),
                          ),
                        ),
                      ],
                      if (item.hasChecklist) ...[
                        const SizedBox(width: 6),
                        _ChecklistProgressPill(
                          key: Key('checklist_pill_${item.id}'),
                          checklist: item.checklist!,
                        ),
                      ],
                      if (waitAge != null) ...[
                        const SizedBox(width: 8),
                        Text(
                          waitAge,
                          style: TextStyle(
                            fontSize: 11.5,
                            color: p.textTertiary,
                            fontFeatures: const [
                              FontFeature.tabularFigures(),
                            ],
                          ),
                        ),
                      ],
                      const SizedBox(width: 4),
                      Icon(
                        _expanded
                            ? Icons.expand_less_rounded
                            : Icons.expand_more_rounded,
                        size: 16,
                        color: p.textTertiary,
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    item.question,
                    maxLines: _expanded ? null : 2,
                    overflow: _expanded
                        ? TextOverflow.visible
                        : TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -0.15,
                      height: 1.35,
                      color: p.textPrimary,
                    ),
                  ),
                  if (_expanded &&
                      item.missionTitle != null &&
                      item.missionTitle!.isNotEmpty) ...[
                    const SizedBox(height: 3),
                    Text(
                      item.missionTitle!,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 12, color: p.textTertiary),
                    ),
                  ],
                  if (drafts.isNotEmpty ||
                      item.discussion.isNotEmpty ||
                      item.discussing ||
                      item.hasVisualOptions) ...[
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      children: [
                        if (drafts.isNotEmpty)
                          _CardMetaPill(
                            icon: Icons.rate_review_outlined,
                            label:
                                '${drafts.length} draft ${drafts.length == 1 ? 'note' : 'notes'}',
                            color: p.signalAmber,
                          ),
                        if (item.discussing)
                          _CardMetaPill(
                            icon: Icons.chat_bubble_outline_rounded,
                            label: 'Waiting reply',
                            color: p.signalViolet,
                          )
                        else if (item.discussion.isNotEmpty)
                          _CardMetaPill(
                            icon: Icons.chat_bubble_outline_rounded,
                            label:
                                '${item.discussion.length} ${item.discussion.length == 1 ? 'msg' : 'msgs'}',
                            color: p.textSecondary,
                          ),
                        if (item.hasVisualOptions && !_expanded)
                          _CardMetaPill(
                            icon: Icons.photo_library_outlined,
                            label: 'Visual options',
                            color: p.textSecondary,
                          ),
                      ],
                    ),
                  ],
                ],
              ),
            ),

            // Expanded options + draft annotations + thread + custom reply
            if (_expanded) ...[
              if (item.structuredOptions.isNotEmpty) ...[
                const SizedBox(height: 10),
                EscalationOptionsList(
                  item: item,
                  store: widget.store,
                  selectedOption: _selectedOption,
                  enabled: item.isClaimable,
                  onSelect: (label) {
                    setState(() {
                      _selectedOption = label;
                      _replyController.clear();
                    });
                  },
                ),
              ] else if (item.recommendation != null &&
                  item.recommendation!.isNotEmpty) ...[
                const SizedBox(height: 8),
                Text(
                  'Recommended: ${item.recommendation!}',
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w500,
                    color: p.signalGreen,
                  ),
                ),
              ],
              if (drafts.isNotEmpty) ...[
                const SizedBox(height: 10),
                DraftAnnotationsList(
                  annotations: drafts,
                  onRemove: (id) =>
                      widget.store.removeDraftAnnotation(item.id, id),
                  onClearAll: () =>
                      widget.store.clearDraftAnnotations(item.id),
                ),
              ],
              if (item.discussion.isNotEmpty || item.discussing) ...[
                const SizedBox(height: 10),
                EscalationThreadList(
                  messages: item.discussion,
                  discussing: item.discussing,
                ),
              ],
              if (item.isClaimable && _showCustomInput) ...[
                const SizedBox(height: 10),
                TextField(
                  key: Key('inbox_reply_${item.id}'),
                  controller: _replyController,
                  minLines: 1,
                  maxLines: 3,
                  autofocus: true,
                  style: TextStyle(fontSize: 13.5, color: p.textPrimary),
                  decoration: const InputDecoration(
                    hintText: 'Write a custom answer...',
                  ),
                  onChanged: (_) => setState(() {}),
                ),
              ],
            ],

            if (item.answerText != null && item.answerText!.isNotEmpty) ...[
              const SizedBox(height: 6),
              Text(
                'Answered: ${item.answerText!}',
                style: TextStyle(fontSize: 12.5, color: p.textSecondary),
              ),
              if (item.answerAnnotations.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  '${item.answerAnnotations.length} inline annotation(s) attached',
                  style: TextStyle(fontSize: 11.5, color: p.textTertiary),
                ),
              ],
            ],

            // Action bar
            if (item.isClaimable) ...[
              const SizedBox(height: 9),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  LinearButton(
                    key: Key('inbox_answer_btn_${item.id}'),
                    label: _primaryActionLabel(pendingAnswer, drafts.length),
                    compact: true,
                    onPressed: widget.store.actionBusy
                        ? null
                        : () => _sendAnswer(pendingAnswer),
                  ),
                  if (!_expanded) ...[
                    if (isRecSelected)
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 4),
                        child: Text(
                          'Recommended',
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w500,
                            color: p.signalGreen,
                          ),
                        ),
                      ),
                    LinearButton(
                      key: Key('inbox_expand_btn_${item.id}'),
                      label: item.options.length > 1
                          ? 'Options (${item.options.length})'
                          : 'More',
                      variant: LinearButtonVariant.secondary,
                      compact: true,
                      onPressed: () {
                        HapticFeedback.selectionClick();
                        setState(() => _expanded = true);
                      },
                    ),
                    if (item.hasDetail)
                      LinearButton(
                        key: Key('inbox_detail_btn_${item.id}'),
                        label: 'Review',
                        icon: Icons.rate_review_outlined,
                        variant: LinearButtonVariant.ghost,
                        compact: true,
                        onPressed: _openDetail,
                      ),
                  ] else ...[
                    LinearButton(
                      label: _showCustomInput ? 'Hide reply' : 'Custom',
                      variant: LinearButtonVariant.secondary,
                      compact: true,
                      onPressed: () {
                        HapticFeedback.selectionClick();
                        setState(() => _showCustomInput = !_showCustomInput);
                      },
                    ),
                    LinearButton(
                      key: Key('inbox_discuss_btn_${item.id}'),
                      label: 'Discuss',
                      variant: LinearButtonVariant.ghost,
                      compact: true,
                      onPressed:
                          widget.store.actionBusy ? null : _openDiscussDialog,
                    ),
                    LinearButton(
                      key: Key('inbox_close_btn_${item.id}'),
                      label: 'Close',
                      variant: LinearButtonVariant.ghost,
                      compact: true,
                      onPressed:
                          widget.store.actionBusy ? null : _openCloseDialog,
                    ),
                    if (item.hasDetail)
                      LinearButton(
                        key: Key('inbox_detail_btn_${item.id}'),
                        label: 'Review',
                        icon: Icons.rate_review_outlined,
                        variant: LinearButtonVariant.ghost,
                        compact: true,
                        onPressed: _openDetail,
                      ),
                  ],
                ],
              ),
            ] else if (item.hasDetail) ...[
              const SizedBox(height: 6),
              LinearButton(
                key: Key('inbox_detail_btn_${item.id}'),
                label: 'Review artifact',
                icon: Icons.rate_review_outlined,
                variant: LinearButtonVariant.ghost,
                compact: true,
                onPressed: _openDetail,
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _CardMetaPill extends StatelessWidget {
  const _CardMetaPill({
    required this.icon,
    required this.label,
    required this.color,
  });

  final IconData icon;
  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(5),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 11.5, color: color),
          const SizedBox(width: 4),
          Text(
            label,
            style: TextStyle(
              fontSize: 10.5,
              fontWeight: FontWeight.w500,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

class _ChecklistProgressPill extends StatelessWidget {
  const _ChecklistProgressPill({super.key, required this.checklist});

  final ChecklistSummary checklist;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final complete = checklist.isComplete;
    final fg = complete ? p.signalGreen : p.textSecondary;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: complete
            ? p.signalGreen.withValues(alpha: 0.14)
            : p.surfaceRaised,
        borderRadius: BorderRadius.circular(999),
        border: Border.all(
          color: complete ? p.signalGreen.withValues(alpha: 0.45) : p.border,
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            '${checklist.done}/${checklist.total}',
            style: TextStyle(
              fontSize: 10.5,
              fontWeight: FontWeight.w600,
              color: fg,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
          const SizedBox(width: 5),
          SizedBox(
            width: 28,
            height: 4,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(999),
              child: LinearProgressIndicator(
                value: checklist.progress,
                backgroundColor: p.border,
                valueColor: AlwaysStoppedAnimation<Color>(p.signalGreen),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Opens a focused bottom sheet to answer a mission's open escalation directly
/// from the Missions list.
Future<void> showQuickEscalationSheet(
  BuildContext context,
  FleetStore store,
  EscalationItem item,
) async {
  HapticFeedback.lightImpact();
  await showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (ctx) {
      final bottomInset = MediaQuery.of(ctx).viewInsets.bottom;
      return Padding(
        padding: EdgeInsets.fromLTRB(16, 4, 16, bottomInset + 20),
        child: SingleChildScrollView(
          child: CompactEscalationCard(
            item: item,
            store: store,
            initiallyExpanded: true,
            onAnswered: () {
              if (Navigator.of(ctx).canPop()) {
                Navigator.of(ctx).pop();
              }
            },
          ),
        ),
      );
    },
  );
}
