import 'package:flutter/material.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../widgets/status_badges.dart';
import 'artifact_viewer_screen.dart';

/// Displays escalations waiting for user response with quick Answer / Discuss / Close actions.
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

        return Scaffold(
          appBar: AppBar(
            title: const Text('Inbox'),
            actions: [
              FilterChip(
                label: Text(_showResolved ? 'All' : 'Open'),
                selected: _showResolved,
                onSelected: (v) => setState(() => _showResolved = v),
              ),
              const SizedBox(width: 4),
              IconButton(
                tooltip: 'Refresh',
                onPressed: store.loading
                    ? null
                    : () => store.refresh(bypassEtag: true),
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          body: RefreshIndicator(
            onRefresh: () => store.refresh(bypassEtag: true),
            child: items.isEmpty
                ? ListView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    children: [
                      const SizedBox(height: 100),
                      Icon(
                        Icons.inbox_outlined,
                        size: 56,
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                      const SizedBox(height: 12),
                      Text(
                        _showResolved
                            ? 'No escalation items yet'
                            : 'All caught up! No open escalations.',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ],
                  )
                : ListView.separated(
                    padding: const EdgeInsets.all(16),
                    itemCount: items.length,
                    separatorBuilder: (_, _) => const SizedBox(height: 12),
                    itemBuilder: (context, index) => _EscalationCard(
                      item: items[index],
                      store: store,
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

  @override
  void dispose() {
    _replyController.dispose();
    super.dispose();
  }

  Future<void> _sendAnswer(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty) return;
    try {
      await widget.store.answerEscalation(
        widget.item.id,
        trimmed,
        machineId: widget.item.machineId,
      );
      if (mounted) {
        _replyController.clear();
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

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 8,
              runSpacing: 6,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                StatusPill(
                  label: item.station,
                  color: scheme.primary,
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
                    color: scheme.secondary,
                  ),
                if (!item.isClaimable)
                  StatusPill(
                    label: item.status,
                    color: const Color(0xFF10B981),
                  ),
              ],
            ),
            if (item.missionTitle != null && item.missionTitle!.isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                item.missionTitle!,
                style: Theme.of(context).textTheme.labelMedium?.copyWith(
                  color: scheme.onSurfaceVariant,
                ),
              ),
            ],
            const SizedBox(height: 8),
            Text(
              item.question,
              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            if (item.recommendation != null &&
                item.recommendation!.isNotEmpty) ...[
              const SizedBox(height: 10),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: const Color(0xFF10B981).withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(
                    color: const Color(0xFF10B981).withValues(alpha: 0.35),
                  ),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Icon(
                      Icons.auto_awesome,
                      size: 16,
                      color: Color(0xFF10B981),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Recommended: ${item.recommendation!}',
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            if (item.options.isNotEmpty) ...[
              const SizedBox(height: 10),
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
              const SizedBox(height: 12),
              TextField(
                key: Key('inbox_reply_${item.id}'),
                controller: _replyController,
                minLines: 1,
                maxLines: 3,
                decoration: const InputDecoration(
                  hintText: 'Type your answer or tap an option above...',
                ),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  FilledButton.icon(
                    key: Key('inbox_answer_btn_${item.id}'),
                    onPressed: widget.store.actionBusy
                        ? null
                        : () => _sendAnswer(
                              _replyController.text.isNotEmpty
                                  ? _replyController.text
                                  : (_selectedOption ??
                                      item.recommendation ??
                                      ''),
                            ),
                    icon: const Icon(Icons.send_rounded, size: 16),
                    label: const Text('Answer'),
                  ),
                  OutlinedButton.icon(
                    key: Key('inbox_discuss_btn_${item.id}'),
                    onPressed:
                        widget.store.actionBusy ? null : _openDiscussDialog,
                    icon: const Icon(Icons.chat_bubble_outline, size: 16),
                    label: const Text('Discuss'),
                  ),
                  TextButton.icon(
                    key: Key('inbox_close_btn_${item.id}'),
                    onPressed:
                        widget.store.actionBusy ? null : _openCloseDialog,
                    icon: const Icon(Icons.close_rounded, size: 16),
                    label: const Text('Close'),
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
