import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/compact_rows.dart';
import '../widgets/lane_timeline.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';
import 'epic_detail_screen.dart';

/// Linear-style Mission Detail view — calm typographic hero, whisper-thin
/// stage progress, CustomPainter lane timeline above the fold, Artifacts,
/// Transfer/Retry controls, and Events.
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
  String _messageMode = 'ask';
  String _mergeMethod = 'squash';
  bool _showFixBox = false;
  final TextEditingController _fixController = TextEditingController();
  final TextEditingController _messageController = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _fixController.dispose();
    _messageController.dispose();
    super.dispose();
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

  Future<void> _sendFixRequest(MissionSummary mission) async {
    final text = _fixController.text.trim();
    if (text.isEmpty) return;
    HapticFeedback.mediumImpact();
    try {
      await widget.store.fixMission(
        mission.repoSlug,
        mission.id,
        text: text,
        machineId: mission.machineId,
      );
      if (mounted) {
        _fixController.clear();
        setState(() => _showFixBox = false);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Fix requested — sent back to build')),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Fix request failed: $e')),
        );
      }
    }
  }

  Future<void> _sendMissionMessage(MissionSummary mission) async {
    final text = _messageController.text.trim();
    if (text.isEmpty) return;
    HapticFeedback.selectionClick();
    try {
      await widget.store.messageMission(
        mission.repoSlug,
        mission.id,
        text: text,
        mode: _messageMode,
        machineId: mission.machineId,
      );
      if (mounted) {
        _messageController.clear();
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              _messageMode == 'instruct'
                  ? 'Instruction sent to coordinator'
                  : 'Question sent to discuss worker',
            ),
          ),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Message failed: $e')),
        );
      }
    }
  }

  Future<void> _confirmLifecycleAction(
    MissionSummary mission,
    String action,
  ) async {
    final reasonController = TextEditingController();
    String selectedMethod = _mergeMethod;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          final isMerge = action == 'merge';
          final isAbort = action == 'abort';
          return AlertDialog(
            title: Text(
              isMerge
                  ? 'Merge PR #${mission.prNumber ?? ''}'
                  : isAbort
                      ? 'Abort ${mission.ticketLabel}?'
                      : 'Close ${mission.ticketLabel}?',
            ),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (isMerge) ...[
                  const Text('Choose merge method and run Finish:'),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: selectedMethod,
                    items: const [
                      DropdownMenuItem(value: 'squash', child: Text('Squash & merge')),
                      DropdownMenuItem(value: 'merge', child: Text('Create merge commit')),
                      DropdownMenuItem(value: 'rebase', child: Text('Rebase & merge')),
                    ],
                    onChanged: (v) {
                      if (v != null) setDialogState(() => selectedMethod = v);
                    },
                  ),
                ] else ...[
                  Text(
                    isAbort
                        ? 'This releases all workers and marks the mission aborted.'
                        : 'This marks the mission done and cleans up the worktree.',
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: reasonController,
                    decoration: InputDecoration(
                      hintText: isAbort
                          ? 'Optional abort reason'
                          : 'Optional close reason',
                    ),
                  ),
                ],
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(false),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: () => Navigator.of(ctx).pop(true),
                child: Text(
                  isMerge
                      ? 'Confirm merge'
                      : isAbort
                          ? 'Confirm abort'
                          : 'Confirm close',
                ),
              ),
            ],
          );
        },
      ),
    );
    final reason = reasonController.text.trim();
    reasonController.dispose();
    if (confirmed != true || !mounted) return;
    setState(() => _mergeMethod = selectedMethod);
    HapticFeedback.mediumImpact();
    try {
      await widget.store.missionAction(
        mission.repoSlug,
        mission.id,
        action: action,
        method: selectedMethod,
        reason: reason.isEmpty ? null : reason,
        machineId: mission.machineId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              action == 'merge'
                  ? 'Merge PR requested ($selectedMethod)'
                  : action == 'close'
                      ? 'Close mission requested'
                      : 'Abort mission requested',
            ),
          ),
        );
        await _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Action failed: $e')),
        );
      }
    }
  }

  void _openParentEpic(MissionSummary mission) {
    final epicId = mission.epic;
    if (epicId == null || epicId.isEmpty) return;
    final matching = widget.store.state.epics.where(
      (e) => e.repoSlug == mission.repoSlug && e.id == epicId,
    );
    final summary = matching.isNotEmpty
        ? matching.first
        : EpicSummary(
            repoSlug: mission.repoSlug,
            id: epicId,
            machineId: mission.machineId,
            machineName: mission.machineName,
            machineStatus: mission.machineStatus,
          );
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => EpicDetailScreen(
          store: widget.store,
          summary: summary,
        ),
      ),
    );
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
        final mission =
            (_detail != null && _detail!.mission.id.isNotEmpty)
                ? _detail!.mission
                : widget.summary;
        final p = FleetPalette.of(context);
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

        final dotColor = stageStatusColor(
          mission.stage,
          mission.status,
          waiting: mission.waiting,
          palette: p,
        );
        final metaParts = <String>[
          if (mission.stage != null) mission.stage!,
          if (mission.machineName != null) mission.machineName!,
          if (mission.prNumber != null) 'PR #${mission.prNumber}',
          if (mission.autopilot) 'Autopilot',
        ];
        final openEscalation =
            findOpenEscalationForMission(widget.store.state, mission);

        Widget buildTimelineSection() {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const LinearSectionHeader(title: 'Agent Lane Timeline'),
              if (_loading)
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
              else if (_error != null)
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
                    'Could not load mission detail: $_error',
                    style: TextStyle(fontSize: 13, color: p.signalRed),
                  ),
                )
              else if (_detail != null)
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: p.surface,
                    borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                    border: Border.all(color: p.border),
                  ),
                  child: LaneTimelineWidget(timeline: _detail!.timeline),
                ),
            ],
          );
        }

        Widget buildArtifactsSection() {
          if (_detail == null) return const SizedBox.shrink();
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: 'Artifacts',
                count: _detail!.artifacts.length,
              ),
              if (_detail!.artifacts.isEmpty)
                Text(
                  'No artifacts published yet.',
                  style: TextStyle(fontSize: 13, color: p.textTertiary),
                )
              else
                LinearGroup(
                  children: _detail!.artifacts.map((art) {
                    return InkWell(
                      key: Key('artifact_tile_${art.index}'),
                      onTap: art.previewable
                          ? () => _openArtifact(mission, art)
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
                                  : art.kind == 'url'
                                      ? Icons.open_in_new_rounded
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
                  }).toList(),
                ),
            ],
          );
        }

        Widget buildControlsSection() {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const LinearSectionHeader(title: 'Controls'),
              LinearGroup(
                children: [
                  Padding(
                    padding: const EdgeInsets.all(13),
                    child: Row(
                      children: [
                        Expanded(
                          child: DropdownButtonFormField<String>(
                            key: const Key('detail_transfer_dropdown'),
                            initialValue: effectiveTarget,
                            isExpanded: true,
                            decoration: const InputDecoration(
                              hintText: 'Target Mac',
                            ),
                            items: transferTargets
                                .map(
                                  (m) => DropdownMenuItem(
                                    value: m.id,
                                    child: Text(
                                      m.name,
                                      overflow: TextOverflow.ellipsis,
                                    ),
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
                        LinearButton(
                          key: const Key('detail_transfer_btn'),
                          label: 'Transfer',
                          variant: LinearButtonVariant.secondary,
                          onPressed: (widget.store.actionBusy ||
                                  effectiveTarget == null)
                              ? null
                              : () => _transferMission(
                                    mission,
                                    effectiveTarget,
                                  ),
                        ),
                      ],
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.all(13),
                    child: Row(
                      children: [
                        Expanded(
                          child: DropdownButtonFormField<String>(
                            key: const Key('detail_retry_stage_dropdown'),
                            initialValue: _selectedRetryStage,
                            isExpanded: true,
                            items: retryStages
                                .map(
                                  (s) => DropdownMenuItem(
                                    value: s,
                                    child: Text(
                                      'Stage: $s',
                                      overflow: TextOverflow.ellipsis,
                                    ),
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
                        LinearButton(
                          key: const Key('detail_retry_btn'),
                          label: 'Retry',
                          variant: LinearButtonVariant.secondary,
                          onPressed: widget.store.actionBusy
                              ? null
                              : () => _retryMission(mission),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ],
          );
        }

        Widget buildSessionSection() {
          final thread = _detail?.thread ?? const <DiscussionMessage>[];
          final discussing = _detail?.discussing ?? false;
          if (mission.terminal && thread.isEmpty && !discussing) {
            return const SizedBox.shrink();
          }
          final isReady = mission.stage == 'ready';
          final isPrStage = mission.stage == 'pr';
          final canMerge =
              !mission.terminal && mission.prNumber != null && (isReady || isPrStage);
          final canFix = !mission.terminal &&
              (isReady || isPrStage || mission.stage == 'review' || mission.stage == 'build');
          final worktreePath = _detail?.git.worktreePath;

          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: isReady ? 'Ready to Merge · Session' : 'Session & Actions',
                count: thread.isNotEmpty ? thread.length : null,
              ),
              LinearGroup(
                children: [
                  if (!mission.terminal)
                    Padding(
                      padding: const EdgeInsets.all(13),
                      child: Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          if (canMerge)
                            LinearButton(
                              key: const Key('detail_merge_btn'),
                              label: 'Merge PR #${mission.prNumber}',
                              variant: LinearButtonVariant.primary,
                              onPressed: widget.store.actionBusy
                                  ? null
                                  : () => _confirmLifecycleAction(mission, 'merge'),
                            ),
                          if (canFix)
                            LinearButton(
                              key: const Key('detail_fix_toggle_btn'),
                              label: _showFixBox ? 'Hide fix box' : 'Request fix',
                              variant: LinearButtonVariant.secondary,
                              onPressed: widget.store.actionBusy
                                  ? null
                                  : () => setState(() => _showFixBox = !_showFixBox),
                            ),
                          if (worktreePath != null && worktreePath.isNotEmpty)
                            LinearButton(
                              key: const Key('detail_copy_worktree_btn'),
                              label: 'Copy worktree',
                              variant: LinearButtonVariant.secondary,
                              onPressed: () {
                                Clipboard.setData(ClipboardData(text: worktreePath));
                                ScaffoldMessenger.of(context).showSnackBar(
                                  const SnackBar(content: Text('Copied worktree path')),
                                );
                              },
                            ),
                          LinearButton(
                            key: const Key('detail_close_btn'),
                            label: 'Close',
                            variant: LinearButtonVariant.secondary,
                            onPressed: widget.store.actionBusy
                                ? null
                                : () => _confirmLifecycleAction(mission, 'close'),
                          ),
                          LinearButton(
                            key: const Key('detail_abort_btn'),
                            label: 'Abort',
                            variant: LinearButtonVariant.destructive,
                            onPressed: widget.store.actionBusy
                                ? null
                                : () => _confirmLifecycleAction(mission, 'abort'),
                          ),
                        ],
                      ),
                    ),
                  if (_showFixBox && canFix)
                    Padding(
                      padding: const EdgeInsets.all(13),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          TextField(
                            key: const Key('detail_fix_input'),
                            controller: _fixController,
                            minLines: 2,
                            maxLines: 4,
                            decoration: const InputDecoration(
                              hintText: 'Describe what failed or needs fixing…',
                            ),
                          ),
                          const SizedBox(height: 8),
                          Align(
                            alignment: Alignment.centerRight,
                            child: LinearButton(
                              key: const Key('detail_fix_send_btn'),
                              label: 'Send back to build',
                              variant: LinearButtonVariant.primary,
                              onPressed: widget.store.actionBusy
                                  ? null
                                  : () => _sendFixRequest(mission),
                            ),
                          ),
                        ],
                      ),
                    ),
                  if (thread.isNotEmpty || discussing)
                    Padding(
                      padding: const EdgeInsets.all(13),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          ...thread.map((msg) {
                            final isUser = msg.isUser;
                            final roleLabel = isUser
                                ? (msg.mode == 'instruct'
                                    ? 'You · instruct'
                                    : 'You · ask')
                                : 'Agent';
                            return Container(
                              margin: const EdgeInsets.only(bottom: 8),
                              padding: const EdgeInsets.all(10),
                              decoration: BoxDecoration(
                                color: isUser ? p.surfaceRaised : p.surface,
                                borderRadius:
                                    BorderRadius.circular(FleetTheme.radiusSm),
                                border: Border.all(color: p.border),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    roleLabel,
                                    style: TextStyle(
                                      fontSize: 11,
                                      fontFamily: FleetTheme.monoFont,
                                      fontWeight: FontWeight.w600,
                                      color: isUser
                                          ? p.signalViolet
                                          : p.textSecondary,
                                    ),
                                  ),
                                  const SizedBox(height: 4),
                                  Text(
                                    msg.text,
                                    style: TextStyle(
                                      fontSize: 13,
                                      color: p.textPrimary,
                                    ),
                                  ),
                                ],
                              ),
                            );
                          }),
                          if (discussing)
                            Text(
                              'Thinking…',
                              style: TextStyle(
                                fontSize: 12,
                                fontStyle: FontStyle.italic,
                                color: p.textSecondary,
                              ),
                            ),
                        ],
                      ),
                    ),
                  if (!mission.terminal)
                    Padding(
                      padding: const EdgeInsets.all(13),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          SegmentedButton<String>(
                            segments: const [
                              ButtonSegment(value: 'ask', label: Text('Ask (read-only)')),
                              ButtonSegment(value: 'instruct', label: Text('Instruct')),
                            ],
                            selected: {_messageMode},
                            onSelectionChanged: (sel) {
                              if (sel.isNotEmpty) {
                                setState(() => _messageMode = sel.first);
                              }
                            },
                          ),
                          const SizedBox(height: 8),
                          Row(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              Expanded(
                                child: TextField(
                                  key: const Key('detail_message_input'),
                                  controller: _messageController,
                                  minLines: 1,
                                  maxLines: 3,
                                  decoration: InputDecoration(
                                    hintText: _messageMode == 'instruct'
                                        ? 'Send instruction to coordinator…'
                                        : 'Ask about diff, tests, or behavior…',
                                  ),
                                ),
                              ),
                              const SizedBox(width: 8),
                              LinearButton(
                                key: const Key('detail_message_send_btn'),
                                label: _messageMode == 'instruct' ? 'Send' : 'Ask',
                                variant: LinearButtonVariant.primary,
                                onPressed: widget.store.actionBusy
                                    ? null
                                    : () => _sendMissionMessage(mission),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ],
          );
        }

        Widget buildActivitySection() {
          if (_detail == null || _detail!.events.isEmpty) {
            return const SizedBox.shrink();
          }
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LinearSectionHeader(
                title: 'Activity',
                count: _detail!.events.length,
              ),
              LinearGroup(
                children: _detail!.events.reversed.take(12).map((ev) {
                  return Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 13,
                      vertical: 9,
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (ev.at != null) ...[
                          SizedBox(
                            width: 44,
                            child: Text(
                              ev.at!,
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
                }).toList(),
              ),
            ],
          );
        }

        return Scaffold(
          appBar: AppBar(
            title: Text(
              mission.ticketLabel,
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
                          StatusDot(
                            color: dotColor,
                            size: 7,
                            glow: mission.waiting,
                          ),
                          const SizedBox(width: 8),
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
                        mission.displayTitle,
                        style: Theme.of(context).textTheme.headlineSmall,
                      ),
                      if (mission.isBundle || mission.droppedTickets.isNotEmpty) ...[
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 6,
                          runSpacing: 6,
                          children: [
                            ...mission.tickets.map(
                              (tk) => Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 8,
                                  vertical: 3,
                                ),
                                decoration: BoxDecoration(
                                  color: p.surfaceRaised,
                                  borderRadius: BorderRadius.circular(6),
                                  border: Border.all(color: p.border),
                                ),
                                child: Text(
                                  tk,
                                  style: TextStyle(
                                    fontSize: 11.5,
                                    fontFamily: FleetTheme.monoFont,
                                    fontWeight: FontWeight.w600,
                                    color: p.textPrimary,
                                  ),
                                ),
                              ),
                            ),
                            ...mission.droppedTickets.map(
                              (dt) => Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 8,
                                  vertical: 3,
                                ),
                                decoration: BoxDecoration(
                                  color: p.surface,
                                  borderRadius: BorderRadius.circular(6),
                                  border: Border.all(color: p.border),
                                ),
                                child: Text(
                                  dt.ticket,
                                  style: TextStyle(
                                    fontSize: 11.5,
                                    fontFamily: FleetTheme.monoFont,
                                    decoration: TextDecoration.lineThrough,
                                    color: p.textTertiary,
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ],
                      const SizedBox(height: 6),
                      Wrap(
                        spacing: 14,
                        runSpacing: 4,
                        children: [
                          Text(
                            '${mission.repoSlug}/${mission.id}',
                            style: TextStyle(
                              fontSize: 12,
                              fontFamily: FleetTheme.monoFont,
                              color: p.textTertiary,
                            ),
                          ),
                          if (_detail?.git.branch != null)
                            Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  Icons.account_tree_outlined,
                                  size: 13,
                                  color: p.textTertiary,
                                ),
                                const SizedBox(width: 4),
                                Text(
                                  _detail!.git.branch!,
                                  style: TextStyle(
                                    fontSize: 12,
                                    fontFamily: FleetTheme.monoFont,
                                    color: p.textTertiary,
                                  ),
                                ),
                              ],
                            ),
                          if (mission.epic != null && mission.epic!.isNotEmpty)
                            GestureDetector(
                              key: const Key('mission_parent_epic_link'),
                              onTap: () => _openParentEpic(mission),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    Icons.layers_rounded,
                                    size: 13,
                                    color: p.signalViolet,
                                  ),
                                  const SizedBox(width: 4),
                                  Text(
                                    'Epic ${mission.epic}',
                                    style: TextStyle(
                                      fontSize: 12,
                                      fontFamily: FleetTheme.monoFont,
                                      fontWeight: FontWeight.w500,
                                      color: p.signalViolet,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                        ],
                      ),
                      if (mission.stagesOrder.isNotEmpty) ...[
                        const SizedBox(height: 14),
                        StageProgressBar(
                          stagesOrder: mission.stagesOrder,
                          stagesSummary: mission.stagesSummary,
                          currentStage: mission.stage,
                          waiting: mission.waiting,
                        ),
                      ],

                      // Inline actionable Escalation card when this mission is waiting
                      if (openEscalation != null) ...[
                        const SizedBox(height: 14),
                        CompactEscalationCard(
                          key: const Key('detail_inline_escalation'),
                          item: openEscalation,
                          store: widget.store,
                          highlightBorder: true,
                          onAnswered: _load,
                        ),
                      ] else if (mission.attention != null &&
                          mission.attention!.isNotEmpty) ...[
                        const SizedBox(height: 14),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 12,
                            vertical: 10,
                          ),
                          decoration: BoxDecoration(
                            color: p.signalAmber.withValues(alpha: 0.10),
                            borderRadius:
                                BorderRadius.circular(FleetTheme.radiusSm),
                            border: Border.all(
                              color: p.signalAmber.withValues(alpha: 0.28),
                            ),
                          ),
                          child: Row(
                            children: [
                              StatusDot(color: p.signalAmber, size: 7),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  mission.attention!,
                                  style: TextStyle(
                                    fontSize: 13,
                                    fontWeight: FontWeight.w500,
                                    color: p.signalAmber,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],

                      const SizedBox(height: 18),
                      buildSessionSection(),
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
                                  buildTimelineSection(),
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
                                  buildControlsSection(),
                                ],
                              ),
                            ),
                          ],
                        )
                      else ...[
                        buildTimelineSection(),
                        if (_detail != null) ...[
                          const SizedBox(height: 22),
                          buildArtifactsSection(),
                        ],
                        const SizedBox(height: 22),
                        buildControlsSection(),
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
