import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/compact_rows.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'coordinator_chat_screen.dart';
import 'mission_detail_screen.dart';
import 'missions_screen.dart';

/// Compact operator cockpit — brings together Needs Attention (1-tap escalations),
/// In Progress (live missions), and Notices into a single scannable view.
/// Adapts from a tight vertical stack on phones to a 2-column split on wide screens.
class InboxScreen extends StatefulWidget {
  const InboxScreen({
    super.key,
    required this.store,
    this.onNavigateTab,
  });

  final FleetStore store;
  final ValueChanged<int>? onNavigateTab;

  @override
  State<InboxScreen> createState() => _InboxScreenState();
}

class _InboxScreenState extends State<InboxScreen> {
  static const int _initialNoticeLimit = 4;
  static const int _maxInlineActiveMissions = 6;

  bool _showResolved = false;
  String _noticeKindFilter = 'all';
  bool _noticesExpanded = false;
  final Set<String> _expandedNoticeIds = {};

  Future<void> _clearSingleNotice(NoticeInfo notice) async {
    HapticFeedback.lightImpact();
    try {
      await widget.store.clearNotice(notice.id, machineId: notice.machineId);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Notice cleared')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Clear failed: $e')),
        );
      }
    }
  }

  Future<void> _clearVisibleNotices(List<NoticeInfo> visible) async {
    if (visible.isEmpty) return;
    if (visible.length > 1) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Clear ${visible.length} notices?'),
          content: const Text(
            'This will clear all currently filtered notices on their Macs.',
          ),
          actions: [
            LinearButton(
              label: 'Cancel',
              variant: LinearButtonVariant.ghost,
              compact: true,
              onPressed: () => Navigator.pop(ctx, false),
            ),
            LinearButton(
              key: const Key('inbox_clear_notices_confirm'),
              label: 'Clear all',
              compact: true,
              onPressed: () => Navigator.pop(ctx, true),
            ),
          ],
        ),
      );
      if (confirmed != true) return;
    }
    HapticFeedback.mediumImpact();
    try {
      final count = await widget.store.clearNotices(visible);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Cleared $count notice(s)')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Bulk clear failed: $e')),
        );
      }
    }
  }

  Color _noticeKindColor(FleetPalette p, String? kind) {
    switch ((kind ?? '').toLowerCase()) {
      case 'error':
      case 'err':
      case 'failed':
      case 'reverted':
        return p.signalRed;
      case 'merged':
      case 'done':
      case 'ok':
        return p.signalGreen;
      default:
        return p.signalAmber;
    }
  }

  void _openMission(MissionSummary mission) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => MissionDetailScreen(
          store: widget.store,
          summary: mission,
        ),
      ),
    );
  }

  Widget _buildAttentionSection({
    required FleetPalette p,
    required FleetStore store,
    required List<EscalationItem> items,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LinearSectionHeader(
          title: _showResolved ? 'All Escalations' : 'Needs Attention',
          count: items.length,
        ),
        if (items.isEmpty)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
            decoration: BoxDecoration(
              color: p.surface,
              borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
              border: Border.all(color: p.border),
            ),
            child: Row(
              children: [
                Icon(
                  Icons.check_circle_outline_rounded,
                  size: 18,
                  color: p.signalGreen,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        _showResolved ? 'No escalations yet' : 'Inbox Zero',
                        style: TextStyle(
                          fontSize: 13.5,
                          fontWeight: FontWeight.w600,
                          color: p.textPrimary,
                        ),
                      ),
                      Text(
                        'No decisions waiting for you.',
                        style: TextStyle(
                          fontSize: 12,
                          color: p.textTertiary,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                LinearButton(
                  key: const Key('inbox_zero_launch_btn'),
                  label: 'New',
                  icon: Icons.add_rounded,
                  variant: LinearButtonVariant.secondary,
                  compact: true,
                  onPressed: () => showLaunchMissionSheet(context, store),
                ),
              ],
            ),
          )
        else
          LinearGroup(
            children: items
                .map(
                  (item) => CompactEscalationCard(
                    key: ValueKey('esc_card_${item.id}'),
                    item: item,
                    store: store,
                  ),
                )
                .toList(growable: false),
          ),
      ],
    );
  }

  Widget _buildAwaitingCommandSection({
    required FleetPalette p,
    required FleetStore store,
    required List<({MissionSummary mission, AwaitingCommandInfo cmd})> entries,
    required bool wide,
  }) {
    return Column(
      key: const Key('inbox_awaiting_command_section'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LinearSectionHeader(
          title: 'Ready for Your Command',
          count: entries.length,
        ),
        LinearGroup(
          children: entries.map((entry) {
            final m = entry.mission;
            final cmd = entry.cmd;
            return CompactMissionRow(
              mission: m,
              wide: wide,
              awaitingCommand: cmd,
              onTap: () => _openMission(m),
              onMerge: cmd.canMerge && !store.actionBusy
                  ? () => showMergeMissionDialog(context, store, m)
                  : null,
            );
          }).toList(growable: false),
        ),
      ],
    );
  }

  Widget _buildInProgressSection({
    required FleetPalette p,
    required FleetStore store,
    required List<MissionSummary> activeMissions,
    required List<QueuedMission> queue,
    required bool wide,
  }) {
    final visibleMissions = activeMissions
        .take(_maxInlineActiveMissions)
        .toList(growable: false);
    final overflowCount = activeMissions.length - visibleMissions.length;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LinearSectionHeader(
          title: 'In Progress',
          count: activeMissions.length,
          trailing: widget.onNavigateTab != null
              ? LinearButton(
                  key: const Key('inbox_view_all_missions_btn'),
                  label: 'All missions',
                  variant: LinearButtonVariant.ghost,
                  compact: true,
                  onPressed: () => widget.onNavigateTab!(1),
                )
              : null,
        ),
        if (visibleMissions.isEmpty && queue.isEmpty)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
            decoration: BoxDecoration(
              color: p.surface,
              borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
              border: Border.all(color: p.border),
            ),
            child: Row(
              children: [
                Icon(Icons.bolt_outlined, size: 17, color: p.textTertiary),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'No active missions running right now.',
                    style: TextStyle(fontSize: 13, color: p.textSecondary),
                  ),
                ),
                LinearButton(
                  label: 'Launch',
                  icon: Icons.add_rounded,
                  variant: LinearButtonVariant.secondary,
                  compact: true,
                  onPressed: () => showLaunchMissionSheet(context, store),
                ),
              ],
            ),
          )
        else ...[
          if (visibleMissions.isNotEmpty)
            LinearGroup(
              children: visibleMissions.map((m) {
                final esc = findOpenEscalationForMission(store.state, m);
                return CompactMissionRow(
                  mission: m,
                  wide: wide,
                  onTap: () => _openMission(m),
                  onAnswer: esc != null
                      ? () => showQuickEscalationSheet(context, store, esc)
                      : null,
                );
              }).toList(growable: false),
            ),
          if (overflowCount > 0 && widget.onNavigateTab != null) ...[
            const SizedBox(height: 6),
            LinearButton(
              label: 'View $overflowCount more active missions',
              variant: LinearButtonVariant.secondary,
              compact: true,
              expand: true,
              onPressed: () => widget.onNavigateTab!(1),
            ),
          ],
          if (queue.isNotEmpty) ...[
            const SizedBox(height: 10),
            InkWell(
              onTap: widget.onNavigateTab != null
                  ? () => widget.onNavigateTab!(1)
                  : null,
              borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
              child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 13,
                  vertical: 9,
                ),
                decoration: BoxDecoration(
                  color: p.surface,
                  borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                  border: Border.all(color: p.border),
                ),
                child: Row(
                  children: [
                    StatusDot(color: p.signalAmber, size: 6.5),
                    const SizedBox(width: 9),
                    Expanded(
                      child: Text(
                        '${queue.length} queued ${queue.length == 1 ? 'mission' : 'missions'} waiting for a Mac',
                        style: TextStyle(
                          fontSize: 12.5,
                          color: p.textSecondary,
                        ),
                      ),
                    ),
                    Icon(
                      Icons.chevron_right_rounded,
                      size: 16,
                      color: p.textTertiary,
                    ),
                  ],
                ),
              ),
            ),
          ],
        ],
      ],
    );
  }

  Widget _buildNoticesSection({
    required FleetPalette p,
    required FleetStore store,
    required List<NoticeInfo> allNotices,
    required List<String> kinds,
    required String activeKind,
    required List<NoticeInfo> filteredNotices,
    required List<NoticeInfo> shownNotices,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LinearSectionHeader(
          title: 'Notices',
          count: filteredNotices.length,
          trailing: LinearButton(
            key: const Key('inbox_clear_visible_notices_btn'),
            label: 'Clear visible',
            variant: LinearButtonVariant.ghost,
            compact: true,
            onPressed: store.actionBusy || filteredNotices.isEmpty
                ? null
                : () => _clearVisibleNotices(filteredNotices),
          ),
        ),
        if (kinds.length > 1) ...[
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final k in ['all', ...kinds])
                  Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: GestureDetector(
                      onTap: () {
                        HapticFeedback.selectionClick();
                        setState(() {
                          _noticeKindFilter = k;
                          _noticesExpanded = false;
                        });
                      },
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 9,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color: activeKind == k
                              ? p.surfaceRaised
                              : Colors.transparent,
                          borderRadius: BorderRadius.circular(
                            FleetTheme.radiusSm,
                          ),
                          border: Border.all(
                            color: activeKind == k ? p.border : p.borderSubtle,
                          ),
                        ),
                        child: Text(
                          k == 'all'
                              ? 'All (${allNotices.length})'
                              : k.toUpperCase(),
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: activeKind == k
                                ? FontWeight.w600
                                : FontWeight.w400,
                            color: activeKind == k
                                ? p.textPrimary
                                : p.textSecondary,
                          ),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(height: 8),
        ],
        LinearGroup(
          children: shownNotices.map((n) {
            final expanded = _expandedNoticeIds.contains(n.id);
            final age = formatIsoAge(n.at);
            final kindLabel = (n.kind ?? 'info').toUpperCase();
            return InkWell(
              onTap: () {
                setState(() {
                  if (expanded) {
                    _expandedNoticeIds.remove(n.id);
                  } else {
                    _expandedNoticeIds.add(n.id);
                  }
                });
              },
              child: Padding(
                padding: const EdgeInsets.fromLTRB(12, 8, 6, 8),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 5),
                      child: StatusDot(
                        color: _noticeKindColor(p, n.kind),
                        size: 6,
                      ),
                    ),
                    const SizedBox(width: 9),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Text(
                                kindLabel,
                                style: TextStyle(
                                  fontFamily: FleetTheme.monoFont,
                                  fontSize: 10,
                                  fontWeight: FontWeight.w600,
                                  color: _noticeKindColor(p, n.kind),
                                ),
                              ),
                              if (n.ticket != null) ...[
                                const SizedBox(width: 6),
                                Text(
                                  n.ticket!,
                                  style: TextStyle(
                                    fontFamily: FleetTheme.monoFont,
                                    fontSize: 11,
                                    color: p.textSecondary,
                                  ),
                                ),
                              ],
                              if (n.machineName != null) ...[
                                const SizedBox(width: 6),
                                Expanded(
                                  child: Text(
                                    n.machineName!,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: TextStyle(
                                      fontSize: 11,
                                      color: p.textTertiary,
                                    ),
                                  ),
                                ),
                              ] else
                                const Spacer(),
                              if (age != null) ...[
                                const SizedBox(width: 6),
                                Text(
                                  age,
                                  style: TextStyle(
                                    fontSize: 11,
                                    color: p.textTertiary,
                                    fontFeatures: const [
                                      FontFeature.tabularFigures(),
                                    ],
                                  ),
                                ),
                              ],
                            ],
                          ),
                          const SizedBox(height: 2),
                          Text(
                            n.text,
                            maxLines: expanded ? null : 1,
                            overflow: expanded
                                ? TextOverflow.visible
                                : TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 12.5,
                              height: 1.35,
                              color: p.textSecondary,
                            ),
                          ),
                        ],
                      ),
                    ),
                    IconButton(
                      tooltip: 'Clear notice',
                      visualDensity: VisualDensity.compact,
                      padding: EdgeInsets.zero,
                      constraints: const BoxConstraints(
                        minWidth: 28,
                        minHeight: 28,
                      ),
                      onPressed: store.actionBusy
                          ? null
                          : () => _clearSingleNotice(n),
                      icon: Icon(
                        Icons.close_rounded,
                        size: 15,
                        color: p.textTertiary,
                      ),
                    ),
                  ],
                ),
              ),
            );
          }).toList(growable: false),
        ),
        if (!_noticesExpanded &&
            filteredNotices.length > _initialNoticeLimit) ...[
          const SizedBox(height: 6),
          LinearButton(
            label:
                'Show ${filteredNotices.length - _initialNoticeLimit} more notices',
            variant: LinearButtonVariant.secondary,
            compact: true,
            expand: true,
            onPressed: () => setState(() => _noticesExpanded = true),
          ),
        ],
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final store = widget.store;
        final p = FleetPalette.of(context);
        final allItems = store.state.items;
        final items = _showResolved
            ? allItems
            : allItems.where((i) => i.isClaimable).toList(growable: false);

        // Missions awaiting operator command without an open Inbox escalation.
        const cmdOrder = {'merge': 0, 'pr_idle': 1, 'attention': 2};
        final awaitingCommandEntries = <({
          MissionSummary mission,
          AwaitingCommandInfo cmd,
        })>[];
        final awaitingIds = <String>{};
        for (final m in store.state.missions) {
          final cmd = resolveAwaitingCommand(store.state, m);
          if (cmd != null) {
            awaitingCommandEntries.add((mission: m, cmd: cmd));
            awaitingIds.add('${m.repoSlug}/${m.id}');
          }
        }
        awaitingCommandEntries.sort((a, b) {
          final oa = cmdOrder[a.cmd.kind] ?? 9;
          final ob = cmdOrder[b.cmd.kind] ?? 9;
          if (oa != ob) return oa.compareTo(ob);
          return (b.mission.updated ?? '').compareTo(a.mission.updated ?? '');
        });

        // Active (non-terminal) missions not already shown in Awaiting Command.
        final activeMissions = store.state.missions
            .where((m) =>
                !m.terminal && !awaitingIds.contains('${m.repoSlug}/${m.id}'))
            .toList(growable: false)
          ..sort((a, b) {
            if (a.waiting != b.waiting) return a.waiting ? -1 : 1;
            return (b.updated ?? '').compareTo(a.updated ?? '');
          });

        final queue = store.state.queue;
        final waitingCount = store.state.openEscalationCount;
        final runningCount = activeMissions.where((m) => !m.waiting).length;

        final allNotices = store.state.notices;
        final kinds = <String>[];
        for (final n in allNotices) {
          final k = (n.kind ?? 'info').toLowerCase();
          if (!kinds.contains(k)) kinds.add(k);
        }
        final activeKind =
            kinds.contains(_noticeKindFilter) ? _noticeKindFilter : 'all';
        final filteredNotices = activeKind == 'all'
            ? allNotices
            : allNotices
                .where((n) => (n.kind ?? 'info').toLowerCase() == activeKind)
                .toList(growable: false);
        final shownNotices = _noticesExpanded ||
                filteredNotices.length <= _initialNoticeLimit
            ? filteredNotices
            : filteredNotices.take(_initialNoticeLimit).toList(growable: false);

        return Scaffold(
          appBar: AppBar(
            title: const Text('Inbox'),
            actions: [
              IconButton(
                key: const Key('inbox_coord_chat_btn'),
                tooltip: 'Coordinator Chat',
                onPressed: () {
                  HapticFeedback.selectionClick();
                  Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => CoordinatorChatScreen(store: store),
                    ),
                  );
                },
                icon: Stack(
                  clipBehavior: Clip.none,
                  children: [
                    const Icon(Icons.chat_bubble_outline_rounded, size: 19),
                    if (store.state.coordinatorChat.discussing)
                      Positioned(
                        right: -2,
                        top: -2,
                        child: Container(
                          width: 7,
                          height: 7,
                          decoration: BoxDecoration(
                            color: p.signalAmber,
                            shape: BoxShape.circle,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
              LinearButton(
                label: _showResolved
                    ? 'All (${allItems.length})'
                    : 'Open ($waitingCount)',
                variant: LinearButtonVariant.secondary,
                compact: true,
                onPressed: () {
                  HapticFeedback.selectionClick();
                  setState(() => _showResolved = !_showResolved);
                },
              ),
              const SizedBox(width: 4),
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
          body: LayoutBuilder(
            builder: (context, constraints) {
              final isTwoCol =
                  constraints.maxWidth >= FleetTheme.twoColumnBreakpoint;
              final hPad =
                  FleetTheme.pageHorizontalPadding(constraints.maxWidth);

              final attentionWidget = _buildAttentionSection(
                p: p,
                store: store,
                items: items,
              );
              final awaitingCommandWidget = awaitingCommandEntries.isNotEmpty
                  ? _buildAwaitingCommandSection(
                      p: p,
                      store: store,
                      entries: awaitingCommandEntries,
                      wide: isTwoCol,
                    )
                  : null;
              final inProgressWidget = _buildInProgressSection(
                p: p,
                store: store,
                activeMissions: activeMissions,
                queue: queue,
                wide: isTwoCol,
              );
              final noticesWidget = allNotices.isNotEmpty
                  ? _buildNoticesSection(
                      p: p,
                      store: store,
                      allNotices: allNotices,
                      kinds: kinds,
                      activeKind: activeKind,
                      filteredNotices: filteredNotices,
                      shownNotices: shownNotices,
                    )
                  : null;

              return AdaptivePageBody(
                maxWidth: isTwoCol
                    ? FleetTheme.wideContentWidth
                    : FleetTheme.maxContentWidth,
                child: RefreshIndicator(
                  onRefresh: () => store.refresh(bypassEtag: true),
                  child: ListView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: EdgeInsets.fromLTRB(hPad, 6, hPad, 32),
                    children: [
                      OperatorPulseStrip(
                        sseConnected: store.sseConnected,
                        waitingCount: waitingCount,
                        readyCount: awaitingCommandEntries.length,
                        runningCount: runningCount,
                        queuedCount: queue.length,
                        onTapReady: widget.onNavigateTab != null
                            ? () => widget.onNavigateTab!(1)
                            : null,
                        onTapRunning: widget.onNavigateTab != null
                            ? () => widget.onNavigateTab!(1)
                            : null,
                      ),
                      const SizedBox(height: 18),
                      if (isTwoCol)
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(
                              flex: 6,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  attentionWidget,
                                  if (awaitingCommandWidget != null) ...[
                                    const SizedBox(height: 20),
                                    awaitingCommandWidget,
                                  ],
                                  if (noticesWidget != null) ...[
                                    const SizedBox(height: 22),
                                    noticesWidget,
                                  ],
                                ],
                              ),
                            ),
                            const SizedBox(width: 24),
                            Expanded(
                              flex: 5,
                              child: inProgressWidget,
                            ),
                          ],
                        )
                      else ...[
                        attentionWidget,
                        if (awaitingCommandWidget != null) ...[
                          const SizedBox(height: 20),
                          awaitingCommandWidget,
                        ],
                        const SizedBox(height: 20),
                        inProgressWidget,
                        if (noticesWidget != null) ...[
                          const SizedBox(height: 20),
                          noticesWidget,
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
