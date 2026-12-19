import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';

/// Persistent two-way chat with the coordinator (no mission required).
class CoordinatorChatScreen extends StatefulWidget {
  const CoordinatorChatScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<CoordinatorChatScreen> createState() => _CoordinatorChatScreenState();
}

class _CoordinatorChatScreenState extends State<CoordinatorChatScreen> {
  final _controller = TextEditingController();
  final _scrollController = ScrollController();
  String? _selectedMachineId;
  bool _sending = false;
  int _lastThreadLen = 0;

  @override
  void dispose() {
    _controller.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollController.hasClients) return;
      _scrollController.animateTo(
        _scrollController.position.maxScrollExtent,
        duration: const Duration(milliseconds: 220),
        curve: Curves.easeOut,
      );
    });
  }

  Future<void> _send() async {
    final text = _controller.text.trim();
    if (text.isEmpty || _sending) return;
    HapticFeedback.lightImpact();
    setState(() => _sending = true);
    final machines = widget.store.state.machines;
    final targetMachine = machines.length > 1
        ? (_selectedMachineId ?? machines.first.id)
        : null;
    try {
      await widget.store.sendCoordinatorMessage(
        text,
        machineId: targetMachine,
      );
      if (!mounted) return;
      _controller.clear();
      _scrollToBottom();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to send: $e')),
      );
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final chat = widget.store.state.coordinatorChat;
        final machines = widget.store.state.machines;
        final showMachinePicker = machines.length > 1;
        if (showMachinePicker &&
            (_selectedMachineId == null ||
                !machines.any((m) => m.id == _selectedMachineId))) {
          _selectedMachineId = machines.first.id;
        }
        if (chat.thread.length != _lastThreadLen) {
          _lastThreadLen = chat.thread.length;
          _scrollToBottom();
        }

        return Scaffold(
          appBar: AppBar(
            title: const Text('Coordinator Chat'),
            actions: [
              if (showMachinePicker)
                Padding(
                  padding: const EdgeInsets.only(right: 12),
                  child: DropdownButtonHideUnderline(
                    child: DropdownButton<String>(
                      value: _selectedMachineId,
                      style: TextStyle(fontSize: 12.5, color: p.textPrimary),
                      dropdownColor: p.surfaceRaised,
                      items: machines
                          .map(
                            (m) => DropdownMenuItem<String>(
                              value: m.id,
                              child: Text(
                                m.status == 'offline'
                                    ? '${m.name} (offline)'
                                    : m.name,
                              ),
                            ),
                          )
                          .toList(growable: false),
                      onChanged: (v) => setState(() => _selectedMachineId = v),
                    ),
                  ),
                ),
            ],
          ),
          body: Column(
            children: [
              Expanded(
                child: chat.thread.isEmpty && !chat.discussing
                    ? Center(
                        child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Text(
                            'Send a general message to the coordinator without starting a mission.',
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontSize: 13.5,
                              color: p.textTertiary,
                            ),
                          ),
                        ),
                      )
                    : ListView.builder(
                        controller: _scrollController,
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 12,
                        ),
                        itemCount:
                            chat.thread.length + (chat.discussing ? 1 : 0),
                        itemBuilder: (context, idx) {
                          if (idx >= chat.thread.length) {
                            return Padding(
                              padding: const EdgeInsets.symmetric(vertical: 8),
                              child: Row(
                                children: [
                                  SizedBox(
                                    width: 14,
                                    height: 14,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2,
                                      color: p.signalViolet,
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  Text(
                                    'Waiting for coordinator reply…',
                                    style: TextStyle(
                                      fontSize: 12.5,
                                      color: p.textSecondary,
                                    ),
                                  ),
                                ],
                              ),
                            );
                          }
                          final msg = chat.thread[idx];
                          return _ChatBubble(
                            message: msg,
                            showMachine: showMachinePicker,
                          );
                        },
                      ),
              ),
              SafeArea(
                top: false,
                child: Container(
                  decoration: BoxDecoration(
                    color: p.surface,
                    border: Border(top: BorderSide(color: p.border)),
                  ),
                  padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Expanded(
                        child: TextField(
                          key: const Key('coord_chat_input'),
                          controller: _controller,
                          minLines: 1,
                          maxLines: 4,
                          textInputAction: TextInputAction.send,
                          onSubmitted: (_) => _send(),
                          decoration: InputDecoration(
                            hintText: 'Message coordinator…',
                            hintStyle: TextStyle(color: p.textTertiary),
                            isDense: true,
                            filled: true,
                            fillColor: p.surfaceRaised,
                            contentPadding: const EdgeInsets.symmetric(
                              horizontal: 12,
                              vertical: 10,
                            ),
                            border: OutlineInputBorder(
                              borderRadius: BorderRadius.circular(10),
                              borderSide: BorderSide(color: p.border),
                            ),
                            enabledBorder: OutlineInputBorder(
                              borderRadius: BorderRadius.circular(10),
                              borderSide: BorderSide(color: p.border),
                            ),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      LinearButton(
                        key: const Key('coord_chat_send_btn'),
                        label: _sending ? '…' : 'Send',
                        variant: LinearButtonVariant.primary,
                        compact: true,
                        onPressed: _sending ? null : _send,
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _ChatBubble extends StatelessWidget {
  const _ChatBubble({required this.message, required this.showMachine});

  final CoordinatorChatMessage message;
  final bool showMachine;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final isUser = message.isUser;
    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: const BoxConstraints(maxWidth: 360),
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
        decoration: BoxDecoration(
          color: isUser ? p.signalViolet.withValues(alpha: 0.14) : p.surfaceRaised,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(
            color: message.isFailed
                ? p.signalRed
                : (isUser ? p.signalViolet.withValues(alpha: 0.35) : p.border),
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  isUser ? 'You' : 'Coordinator',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: p.textSecondary,
                  ),
                ),
                if (showMachine &&
                    message.machineName != null &&
                    message.machineName!.isNotEmpty) ...[
                  const SizedBox(width: 6),
                  Text(
                    message.machineName!,
                    style: TextStyle(fontSize: 10.5, color: p.textTertiary),
                  ),
                ],
                if (message.status == 'sending') ...[
                  const SizedBox(width: 6),
                  Text(
                    'sending…',
                    style: TextStyle(fontSize: 10.5, color: p.textTertiary),
                  ),
                ],
              ],
            ),
            const SizedBox(height: 3),
            SelectableText(
              message.text,
              style: TextStyle(fontSize: 13.5, color: p.textPrimary, height: 1.38),
            ),
            if (message.isFailed && message.error != null) ...[
              const SizedBox(height: 4),
              Text(
                'Failed: ${message.error}',
                style: TextStyle(fontSize: 11, color: p.signalRed),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
