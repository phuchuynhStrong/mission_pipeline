import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';

/// Linear-style calm escalation triage queue — zero pill clutter, crisp
/// inline metadata, selectable option rows, and one-tap primary approval.
class InboxScreen extends StatefulWidget {
  const InboxScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<InboxScreen> createState() => _InboxScreenState();
}

class _InboxScreenState extends State<InboxScreen> {
  bool _showResolved = false;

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

        return Scaffold(
          appBar: AppBar(
            title: const Text('Inbox'),
            actions: [
              LinearButton(
                label: _showResolved
                    ? 'All (${allItems.length})'
                    : 'Open (${store.state.openEscalationCount})',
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
          body: AdaptivePageBody(
            child: RefreshIndicator(
              onRefresh: () => store.refresh(bypassEtag: true),
              child: items.isEmpty
                  ? ListView(
                      physics: const AlwaysScrollableScrollPhysics(),
                      padding: const EdgeInsets.all(32),
                      children: [
                        const SizedBox(height: 96),
                        Center(
                          child: Icon(
                            Icons.check_circle_outline_rounded,
                            size: 36,
                            color: p.textTertiary,
                          ),
                        ),
                        const SizedBox(height: 14),
                        Text(
                          _showResolved
                              ? 'No escalations yet'
                              : 'All caught up',
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 6),
                        Text(
                          'Review stops, risk gates, and agent questions across your Macs appear here.',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            fontSize: 13.5,
                            color: p.textSecondary,
                          ),
                        ),
                      ],
                    )
                  : ListView.separated(
                      padding: const EdgeInsets.fromLTRB(20, 8, 20, 32),
                      itemCount: items.length,
                      separatorBuilder: (_, _) => Divider(
                        height: 36,
                        thickness: 1,
                        color: p.borderSubtle,
                      ),
                      itemBuilder: (context, index) => _EscalationItemView(
                        item: items[index],
                        store: store,
                      ),
                    ),
            ),
          ),
        );
      },
    );
  }
}

class _EscalationItemView extends StatefulWidget {
  const _EscalationItemView({required this.item, required this.store});

  final EscalationItem item;
  final FleetStore store;

  @override
  State<_EscalationItemView> createState() => _EscalationItemViewState();
}

class _EscalationItemViewState extends State<_EscalationItemView> {
  final _replyController = TextEditingController();
  String? _selectedOption;
  bool _showCustomInput = false;

  @override
  void initState() {
    super.initState();
    if (widget.item.recommendation != null &&
        widget.item.options.contains(widget.item.recommendation)) {
      _selectedOption = widget.item.recommendation;
    }
  }

  @override
  void dispose() {
    _replyController.dispose();
    super.dispose();
  }

  Future<void> _sendAnswer(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty) {
      setState(() => _showCustomInput = true);
      return;
    }
    HapticFeedback.mediumImpact();
    try {
      await widget.store.answerEscalation(
        widget.item.id,
        trimmed,
        machineId: widget.item.machineId,
      );
      if (mounted) {
        _replyController.clear();
        setState(() => _showCustomInput = false);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Answer sent to coordinator')),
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
          decoration: const InputDecoration(
            hintText: 'Reason (optional)',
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
        builder: (_) => ArtifactViewerScreen(
          title: widget.item.missionTicket ?? widget.item.station,
          loader: () => widget.store.fetchItemDetail(
            widget.item.id,
            machineId: widget.item.machineId,
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final item = widget.item;
    final p = FleetPalette.of(context);
    final waitAge = formatIsoAge(item.created);
    final pendingAnswer = _replyController.text.trim().isNotEmpty
        ? _replyController.text.trim()
        : (_selectedOption ?? item.recommendation ?? '');

    final metaParts = <String>[
      item.station.replaceAll('_', ' '),
      if (item.missionTicket != null) item.missionTicket!,
      if (item.machineName != null) item.machineName!,
    ];

    final dotColor = !item.isClaimable
        ? p.signalGreen
        : item.status == 'delivery_failed'
            ? p.signalRed
            : p.signalAmber;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Quiet single-line metadata header
        Row(
          children: [
            StatusDot(color: dotColor, size: 7, glow: item.isClaimable),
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
            if (waitAge != null) ...[
              const SizedBox(width: 8),
              Text(
                waitAge,
                style: TextStyle(
                  fontSize: 12,
                  color: p.textTertiary,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ],
        ),
        const SizedBox(height: 10),

        // Question headline
        Text(
          item.question,
          style: TextStyle(
            fontSize: 15.5,
            fontWeight: FontWeight.w600,
            letterSpacing: -0.2,
            height: 1.38,
            color: p.textPrimary,
          ),
        ),

        if (item.missionTitle != null && item.missionTitle!.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(
            item.missionTitle!,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(fontSize: 13, color: p.textTertiary),
          ),
        ],

        // Clean vertical selectable option rows (zero pill soup)
        if (item.options.isNotEmpty) ...[
          const SizedBox(height: 14),
          LinearGroup(
            children: item.options.map((opt) {
              final selected = _selectedOption == opt;
              final isRec = item.recommendation == opt;
              return InkWell(
                onTap: item.isClaimable
                    ? () {
                        HapticFeedback.selectionClick();
                        setState(() {
                          _selectedOption = opt;
                          _replyController.clear();
                        });
                      }
                    : null,
                child: Container(
                  color: selected ? p.surfaceRaised : Colors.transparent,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: 11,
                  ),
                  child: Row(
                    children: [
                      Container(
                        width: 15,
                        height: 15,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: selected ? p.primaryBg : Colors.transparent,
                          border: Border.all(
                            color: selected ? p.primaryBg : p.border,
                            width: 1.4,
                          ),
                        ),
                        child: selected
                            ? Icon(Icons.check, size: 10, color: p.primaryFg)
                            : null,
                      ),
                      const SizedBox(width: 11),
                      Expanded(
                        child: Text(
                          opt,
                          style: TextStyle(
                            fontSize: 13.5,
                            fontWeight:
                                selected ? FontWeight.w500 : FontWeight.w400,
                            color: selected ? p.textPrimary : p.textSecondary,
                          ),
                        ),
                      ),
                      if (isRec) ...[
                        const SizedBox(width: 8),
                        Text(
                          'Recommended',
                          style: TextStyle(
                            fontSize: 11.5,
                            fontWeight: FontWeight.w500,
                            color: p.signalGreen,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              );
            }).toList(),
          ),
        ] else if (item.recommendation != null &&
            item.recommendation!.isNotEmpty) ...[
          const SizedBox(height: 10),
          Text(
            'Recommended: ${item.recommendation!}',
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.w500,
              color: p.signalGreen,
            ),
          ),
        ],

        if (item.answerText != null && item.answerText!.isNotEmpty) ...[
          const SizedBox(height: 10),
          Text(
            'Answered: ${item.answerText!}',
            style: TextStyle(fontSize: 13, color: p.textSecondary),
          ),
        ],

        if (item.isClaimable) ...[
          if (_showCustomInput) ...[
            const SizedBox(height: 12),
            TextField(
              key: Key('inbox_reply_${item.id}'),
              controller: _replyController,
              minLines: 1,
              maxLines: 3,
              autofocus: true,
              style: TextStyle(fontSize: 14, color: p.textPrimary),
              decoration: const InputDecoration(
                hintText: 'Write a custom answer...',
              ),
              onChanged: (_) => setState(() {}),
            ),
          ],
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              LinearButton(
                key: Key('inbox_answer_btn_${item.id}'),
                label: 'Approve',
                compact: true,
                onPressed: widget.store.actionBusy
                    ? null
                    : () => _sendAnswer(pendingAnswer),
              ),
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
                onPressed: widget.store.actionBusy ? null : _openCloseDialog,
              ),
              if (item.hasDetail)
                LinearButton(
                  key: Key('inbox_detail_btn_${item.id}'),
                  label: 'Detail',
                  variant: LinearButtonVariant.ghost,
                  compact: true,
                  onPressed: _openDetail,
                ),
            ],
          ),
        ] else if (item.hasDetail) ...[
          const SizedBox(height: 10),
          LinearButton(
            label: 'View detail',
            variant: LinearButtonVariant.ghost,
            compact: true,
            onPressed: _openDetail,
          ),
        ],
      ],
    );
  }
}
