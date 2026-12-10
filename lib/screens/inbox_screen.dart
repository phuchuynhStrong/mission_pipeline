import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';

/// Displays escalations waiting for user response with 1-tap recommended action
/// and progressive custom reply / discuss / close controls.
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
        final allItems = store.state.items;
        final items = _showResolved
            ? allItems
            : allItems.where((i) => i.isClaimable).toList(growable: false);
        final scheme = Theme.of(context).colorScheme;

        return Scaffold(
          appBar: AppBar(
            title: const Text('Inbox'),
            actions: [
              ChoiceChip(
                label: Text(_showResolved ? 'All (${allItems.length})' : 'Open (${store.state.openEscalationCount})'),
                selected: _showResolved,
                onSelected: (v) {
                  HapticFeedback.selectionClick();
                  setState(() => _showResolved = v);
                },
              ),
              const SizedBox(width: 4),
              IconButton(
                tooltip: 'Refresh',
                onPressed: store.loading
                    ? null
                    : () => store.refresh(bypassEtag: true),
                icon: const Icon(Icons.refresh_rounded),
              ),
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
                        const SizedBox(height: 80),
                        Center(
                          child: Container(
                            width: 64,
                            height: 64,
                            decoration: BoxDecoration(
                              color: FleetColors.emerald.withValues(alpha: 0.12),
                              shape: BoxShape.circle,
                            ),
                            child: const Icon(
                              Icons.check_circle_outline_rounded,
                              size: 34,
                              color: FleetColors.emerald,
                            ),
                          ),
                        ),
                        const SizedBox(height: 16),
                        Text(
                          _showResolved
                              ? 'No escalations recorded yet'
                              : 'All caught up',
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.titleLarge,
                        ),
                        const SizedBox(height: 8),
                        Text(
                          'Review stops, risk gates, and agent questions across your connected Macs will appear here for one-tap decisions.',
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    )
                  : ListView.separated(
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
                      itemCount: items.length,
                      separatorBuilder: (_, _) => const SizedBox(height: 12),
                      itemBuilder: (context, index) => _EscalationCard(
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

class _EscalationCard extends StatefulWidget {
  const _EscalationCard({required this.item, required this.store});

  final EscalationItem item;
  final FleetStore store;

  @override
  State<_EscalationCard> createState() => _EscalationCardState();
}

class _EscalationCardState extends State<_EscalationCard> {
  final _replyController = TextEditingController();
  String? _selectedOption;
  bool _showCustomInput = false;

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
        setState(() {
          _selectedOption = null;
          _showCustomInput = false;
        });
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
        title: const Text('Discuss with Coordinator'),
        content: TextField(
          controller: ctrl,
          maxLines: 3,
          autofocus: true,
          decoration: const InputDecoration(
            hintText: 'Ask a follow-up question without closing the item...',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: const Text('Send'),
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
            labelText: 'Reason (optional)',
            hintText: 'e.g. Resolved manually',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: const Text('Close Item'),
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
    final scheme = Theme.of(context).colorScheme;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final waitAge = formatIsoAge(item.created);
    final pendingAnswer = _replyController.text.trim().isNotEmpty
        ? _replyController.text.trim()
        : (_selectedOption ?? item.recommendation ?? '');

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Metadata header row
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      StatusPill(
                        label: item.station.replaceAll('_', ' '),
                        color: item.status == 'delivery_failed'
                            ? FleetColors.crimson
                            : scheme.primary,
                        icon: Icons.flag_outlined,
                      ),
                      if (item.machineName != null)
                        MachineBadge(
                          name: item.machineName!,
                          status: item.machineStatus,
                        ),
                      if (item.missionTicket != null)
                        StatusPill(
                          label: item.missionTicket!,
                          color: FleetColors.slateMuted,
                        ),
                      if (!item.isClaimable)
                        StatusPill(
                          label: item.status,
                          color: FleetColors.emerald,
                        ),
                    ],
                  ),
                ),
                if (waitAge != null) ...[
                  const SizedBox(width: 8),
                  Text(
                    waitAge,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                ],
              ],
            ),

            if (item.missionTitle != null && item.missionTitle!.isNotEmpty) ...[
              const SizedBox(height: 10),
              Text(
                item.missionTitle!,
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: scheme.onSurfaceVariant,
                  fontWeight: FontWeight.w500,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],

            const SizedBox(height: 6),
            Text(
              item.question,
              style: Theme.of(context).textTheme.titleMedium,
            ),

            if (item.recommendation != null &&
                item.recommendation!.isNotEmpty) ...[
              const SizedBox(height: 12),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color: FleetColors.emerald.withValues(
                    alpha: isDark ? 0.14 : 0.09,
                  ),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(
                    color: FleetColors.emerald.withValues(
                      alpha: isDark ? 0.34 : 0.28,
                    ),
                  ),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Padding(
                      padding: EdgeInsets.only(top: 1),
                      child: Icon(
                        Icons.auto_awesome_rounded,
                        size: 16,
                        color: FleetColors.emerald,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Recommended: ${item.recommendation!}',
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          fontWeight: FontWeight.w600,
                          color: isDark
                              ? FleetColors.emeraldLightText
                              : FleetColors.emeraldDarkText,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],

            if (item.options.isNotEmpty) ...[
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: item.options.map((opt) {
                  final selected = _selectedOption == opt;
                  return ChoiceChip(
                    label: Text(opt),
                    selected: selected,
                    onSelected: item.isClaimable
                        ? (isSel) {
                            HapticFeedback.selectionClick();
                            setState(() {
                              _selectedOption = isSel ? opt : null;
                              if (isSel) _replyController.text = opt;
                            });
                          }
                        : null,
                  );
                }).toList(),
              ),
            ],

            if (item.answerText != null && item.answerText!.isNotEmpty) ...[
              const SizedBox(height: 10),
              Text(
                'Answered: ${item.answerText!}',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: scheme.onSurfaceVariant,
                ),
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
                  FilledButton.icon(
                    key: Key('inbox_answer_btn_${item.id}'),
                    onPressed: widget.store.actionBusy
                        ? null
                        : () => _sendAnswer(pendingAnswer),
                    icon: const Icon(Icons.send_rounded, size: 16),
                    label: Text(
                      _selectedOption == null &&
                              _replyController.text.trim().isEmpty &&
                              item.recommendation != null
                          ? 'Approve Recommended'
                          : 'Answer',
                    ),
                  ),
                  OutlinedButton.icon(
                    onPressed: () {
                      HapticFeedback.selectionClick();
                      setState(() => _showCustomInput = !_showCustomInput);
                    },
                    icon: Icon(
                      _showCustomInput
                          ? Icons.keyboard_hide_outlined
                          : Icons.edit_outlined,
                      size: 16,
                    ),
                    label: Text(_showCustomInput ? 'Hide' : 'Custom'),
                  ),
                  OutlinedButton.icon(
                    key: Key('inbox_discuss_btn_${item.id}'),
                    onPressed:
                        widget.store.actionBusy ? null : _openDiscussDialog,
                    icon: const Icon(Icons.chat_bubble_outline_rounded, size: 16),
                    label: const Text('Discuss'),
                  ),
                  TextButton(
                    key: Key('inbox_close_btn_${item.id}'),
                    onPressed:
                        widget.store.actionBusy ? null : _openCloseDialog,
                    child: const Text('Close'),
                  ),
                  if (item.hasDetail)
                    TextButton.icon(
                      key: Key('inbox_detail_btn_${item.id}'),
                      onPressed: _openDetail,
                      icon: const Icon(Icons.article_outlined, size: 16),
                      label: const Text('Detail'),
                    ),
                ],
              ),
            ] else if (item.hasDetail) ...[
              const SizedBox(height: 8),
              TextButton.icon(
                onPressed: _openDetail,
                icon: const Icon(Icons.article_outlined, size: 16),
                label: const Text('View Detail'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
