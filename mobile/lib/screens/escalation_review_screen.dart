import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../api/hub_client.dart';
import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/visual_options.dart';

/// Plannotator-inspired Split Review workspace for inspecting an escalation's
/// artifact (text/diff/markdown/guided_review/image/HTML), detecting stale
/// snapshots, adding line-anchored or image-pin draft annotations, and sending
/// an answer or discussion follow-up — all from one responsive screen.
class EscalationReviewScreen extends StatefulWidget {
  const EscalationReviewScreen({
    super.key,
    required this.store,
    required this.item,
    this.webViewBuilder,
  });

  final FleetStore store;
  final EscalationItem item;
  final Widget Function(String html)? webViewBuilder;

  @override
  State<EscalationReviewScreen> createState() => _EscalationReviewScreenState();
}

class _EscalationReviewScreenState extends State<EscalationReviewScreen> {
  final _replyController = TextEditingController();
  final _annNoteController = TextEditingController();

  String _version = 'current'; // 'current' | 'sent'
  String _guidedMode = 'guided'; // 'guided' | 'raw'
  int _mobileTab = 0; // 0 = Artifact, 1 = Decision
  bool _fullscreenArtifact = false;

  bool _loading = true;
  String? _error;
  ItemDetailMeta? _meta;
  ArtifactContent? _content;
  GuidedReviewResponse? _guided;
  WebViewController? _webController;

  // Decision pane state
  String? _selectedOption;
  final Map<String, String> _pickedChoices = {};

  // Line-anchored annotation selection state
  String? _selFile;
  int? _selStart;
  int? _selEnd;
  String? _selQuote;

  // Image-pin draft state
  Offset? _pinDraftPct; // (x_pct, y_pct) in 0..100
  String? _activePinId;

  EscalationItem get _liveItem {
    for (final it in widget.store.state.items) {
      if (it.id == widget.item.id) return it;
    }
    return widget.item;
  }

  @override
  void initState() {
    super.initState();
    final it = _liveItem;
    if (it.recommendation != null && it.options.contains(it.recommendation)) {
      _selectedOption = it.recommendation;
    } else if (it.options.isNotEmpty) {
      _selectedOption = it.options.first;
    }
    if (!it.hasDetail) {
      _mobileTab = 1;
      _loading = false;
    } else {
      _loadArtifact(version: 'current');
    }
  }

  @override
  void dispose() {
    _replyController.dispose();
    _annNoteController.dispose();
    super.dispose();
  }

  void _clearAnnotationDraft() {
    _selFile = null;
    _selStart = null;
    _selEnd = null;
    _selQuote = null;
    _pinDraftPct = null;
    _annNoteController.clear();
  }

  Future<void> _loadArtifact({required String version}) async {
    final item = _liveItem;
    setState(() {
      _version = version;
      _loading = true;
      _error = null;
      _clearAnnotationDraft();
    });

    try {
      ItemDetailMeta? meta;
      try {
        meta = await widget.store.fetchItemDetailMeta(
          item.id,
          version: version,
          machineId: item.machineId,
        );
      } catch (_) {
        // Backwards-compatible fallback for older hubs/bridges without ?meta=1.
        meta = null;
      }

      if (!mounted) return;

      var effectiveVersion = version;
      if (meta != null &&
          version == 'current' &&
          !meta.liveExists &&
          meta.snapshotAvailable) {
        effectiveVersion = 'sent';
        try {
          meta = await widget.store.fetchItemDetailMeta(
            item.id,
            version: 'sent',
            machineId: item.machineId,
          );
        } catch (_) {
          // Keep previous meta if re-fetch fails.
        }
      }

      if (!mounted) return;

      GuidedReviewResponse? guided;
      ArtifactContent? content;

      if (meta != null && meta.isGuidedReview) {
        try {
          guided = await widget.store.fetchItemGuidedReview(
            item.id,
            version: effectiveVersion,
            machineId: item.machineId,
          );
        } catch (_) {
          guided = null;
        }
      }

      content = await widget.store.fetchItemDetail(
        item.id,
        version: effectiveVersion,
        machineId: item.machineId,
      );

      if (!mounted) return;

      WebViewController? webCtrl;
      if (content.isHtml && widget.webViewBuilder == null) {
        webCtrl = WebViewController()
          ..setJavaScriptMode(JavaScriptMode.unrestricted)
          ..loadHtmlString(content.content);
      }

      setState(() {
        _version = effectiveVersion;
        _meta = meta;
        _guided = guided;
        _content = content;
        _webController = webCtrl;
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

  void _onTapLine({
    required String filename,
    required int lineNumber,
    required List<String> allLines,
    required int startLineNum,
  }) {
    HapticFeedback.selectionClick();
    setState(() {
      if (_selFile == filename && _selStart != null) {
        if (_selStart == lineNumber && _selEnd == lineNumber) {
          _clearAnnotationDraft();
          return;
        }
        final a = _selStart!;
        _selStart = a < lineNumber ? a : lineNumber;
        _selEnd = a < lineNumber ? lineNumber : a;
      } else {
        _selFile = filename;
        _selStart = lineNumber;
        _selEnd = lineNumber;
        _annNoteController.clear();
      }
      final fromIdx = (_selStart! - startLineNum).clamp(0, allLines.length - 1);
      final toIdx = (_selEnd! - startLineNum).clamp(fromIdx, allLines.length - 1);
      _selQuote = allLines.sublist(fromIdx, toIdx + 1).join('\n');
    });
  }

  void _commitLineAnnotation() {
    final comment = _annNoteController.text.trim();
    if (comment.isEmpty || _selStart == null) return;
    HapticFeedback.lightImpact();
    widget.store.addDraftAnnotation(
      _liveItem.id,
      DraftAnnotation(
        kind: 'line',
        file: _selFile ?? _meta?.filename ?? _content?.filename,
        lineStart: _selStart,
        lineEnd: _selEnd ?? _selStart,
        quote: _selQuote,
        comment: comment,
        version: _version,
      ),
    );
    setState(_clearAnnotationDraft);
  }

  void _commitPinAnnotation() {
    final comment = _annNoteController.text.trim();
    final pct = _pinDraftPct;
    if (comment.isEmpty || pct == null) return;
    HapticFeedback.lightImpact();
    final added = widget.store.addDraftAnnotation(
      _liveItem.id,
      DraftAnnotation(
        kind: 'image_pin',
        file: _meta?.filename ?? _content?.filename ?? 'image',
        xPct: pct.dx,
        yPct: pct.dy,
        comment: comment,
        version: _version,
      ),
    );
    setState(() {
      _clearAnnotationDraft();
      _activePinId = added.id;
    });
  }

  String _pendingAnswer(EscalationItem item) {
    final typed = _replyController.text.trim();
    if (item.choices.isNotEmpty) {
      return earlyChoicesAnswer(item.choices, _pickedChoices, ownWords: typed);
    }
    return typed.isNotEmpty
        ? typed
        : (_selectedOption ?? item.recommendation ?? '');
  }

  Future<void> _sendAnswer() async {
    final item = _liveItem;
    final drafts = widget.store.draftAnnotationsFor(item.id);
    final pendingText = _pendingAnswer(item);
    if (pendingText.isEmpty && drafts.isEmpty) return;

    HapticFeedback.mediumImpact();
    try {
      await widget.store.answerEscalation(
        item.id,
        pendingText,
        machineId: item.machineId,
        annotations: drafts,
      );
      if (!mounted) return;
      _replyController.clear();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            drafts.isNotEmpty
                ? 'Answer + ${drafts.length} annotation(s) sent'
                : 'Answer sent to coordinator',
          ),
        ),
      );
      Navigator.of(context).pop();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to answer: $e')),
      );
    }
  }

  Future<void> _sendDiscuss() async {
    final item = _liveItem;
    final drafts = widget.store.draftAnnotationsFor(item.id);
    final text = _replyController.text.trim();
    if (text.isEmpty && drafts.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Write a message or add an inline annotation first'),
        ),
      );
      return;
    }

    HapticFeedback.lightImpact();
    try {
      await widget.store.discussEscalation(
        item.id,
        text,
        machineId: item.machineId,
        annotations: drafts,
      );
      if (!mounted) return;
      _replyController.clear();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            drafts.isNotEmpty
                ? 'Follow-up + ${drafts.length} annotation(s) sent'
                : 'Discussion message sent',
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Discuss failed: $e')),
      );
    }
  }

  Future<void> _closeEscalation() async {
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
        _liveItem.id,
        reason: reason.isEmpty ? null : reason,
        machineId: _liveItem.machineId,
      );
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Escalation closed')),
      );
      Navigator.of(context).pop();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Close failed: $e')),
      );
    }
  }

  Widget _buildStaleBanner(FleetPalette p) {
    final meta = _meta;
    if (meta == null || !meta.snapshotAvailable) return const SizedBox.shrink();
    final isStale = meta.stale || !meta.liveExists;
    if (!isStale) return const SizedBox.shrink();

    final desc = meta.liveExists
        ? 'Live file changed after this escalation was sent.'
        : 'Live file missing — showing frozen sent snapshot.';

    return Container(
      key: const Key('review_stale_banner'),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: p.signalAmber.withValues(alpha: 0.12),
        border: Border(
          bottom: BorderSide(color: p.signalAmber.withValues(alpha: 0.35)),
        ),
      ),
      child: Wrap(
        spacing: 10,
        runSpacing: 6,
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.warning_amber_rounded,
                size: 16,
                color: p.signalAmber,
              ),
              const SizedBox(width: 7),
              Flexible(
                child: Text(
                  desc,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w500,
                    color: p.textPrimary,
                  ),
                ),
              ),
            ],
          ),
          _VersionToggle(
            version: _version,
            liveExists: meta.liveExists,
            onSelect: (v) {
              if (v != _version) _loadArtifact(version: v);
            },
          ),
        ],
      ),
    );
  }

  Widget _buildArtifactToolbar(FleetPalette p) {
    final filename =
        _meta?.filename ?? _content?.filename ?? _liveItem.detailPath?.split('/').last ?? 'artifact';
    final isGuided = _guided != null;
    final showVersionPill =
        _meta != null && _meta!.snapshotAvailable && !_meta!.stale && _meta!.liveExists;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
      decoration: BoxDecoration(
        color: p.surface,
        border: Border(bottom: BorderSide(color: p.borderSubtle)),
      ),
      child: Row(
        children: [
          Icon(
            _meta?.isImage == true || _content?.isImage == true
                ? Icons.image_outlined
                : isGuided
                    ? Icons.route_rounded
                    : Icons.description_outlined,
            size: 15,
            color: p.textTertiary,
          ),
          const SizedBox(width: 7),
          Expanded(
            child: Text(
              filename,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontFamily: FleetTheme.monoFont,
                fontSize: 11.5,
                fontWeight: FontWeight.w600,
                color: p.textSecondary,
              ),
            ),
          ),
          if (isGuided) ...[
            const SizedBox(width: 8),
            _SmallSegment(
              options: const [('guided', 'Guided'), ('raw', 'Raw')],
              selected: _guidedMode,
              onSelect: (m) {
                HapticFeedback.selectionClick();
                setState(() {
                  _guidedMode = m;
                  _clearAnnotationDraft();
                });
              },
            ),
          ],
          if (showVersionPill) ...[
            const SizedBox(width: 8),
            _VersionToggle(
              version: _version,
              liveExists: true,
              onSelect: (v) {
                if (v != _version) _loadArtifact(version: v);
              },
            ),
          ],
        ],
      ),
    );
  }

  bool _togglingChecklist = false;

  Future<void> _toggleChecklistItem(ChecklistItem entry, bool nextChecked) async {
    final meta = _meta;
    final sha = meta?.currentSha256;
    if (meta == null || sha == null || sha.isEmpty || _togglingChecklist) return;
    final item = _liveItem;
    setState(() => _togglingChecklist = true);
    try {
      final res = await widget.store.toggleItemChecklist(
        item.id,
        lineIndex: entry.lineIndex,
        checked: nextChecked,
        baseSha256: sha,
        machineId: item.machineId,
      );
      if (!mounted) return;
      final nextSha = res['sha256'] is String ? res['sha256'] as String : sha;
      final nextChecklist = ChecklistSummary.tryParse(res['checklist']);
      setState(() {
        _meta = ItemDetailMeta(
          detailPath: meta.detailPath,
          filename: meta.filename,
          kind: meta.kind,
          contentType: meta.contentType,
          editable: meta.editable,
          checklist: nextChecklist ?? meta.checklist,
          stale: meta.stale,
          snapshotAvailable: meta.snapshotAvailable,
          liveExists: meta.liveExists,
          sentSha256: meta.sentSha256,
          currentSha256: nextSha,
          capturedAt: meta.capturedAt,
          version: meta.version,
        );
        if (_content != null) {
          final lines = _content!.content.split('\n');
          if (entry.lineIndex >= 0 && entry.lineIndex < lines.length) {
            lines[entry.lineIndex] = lines[entry.lineIndex].replaceFirst(
              RegExp(r'\[[ xX]\]'),
              nextChecked ? '[x]' : '[ ]',
            );
            _content = ArtifactContent(
              content: lines.join('\n'),
              isHtml: _content!.isHtml,
              contentType: _content!.contentType,
              bytes: _content!.bytes,
              filename: _content!.filename,
              detailVersion: _content!.detailVersion,
              stale: _content!.stale,
              snapshotAvailable: _content!.snapshotAvailable,
            );
          }
        }
      });
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Checklist update failed: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _togglingChecklist = false);
    }
  }

  Widget _buildInteractiveChecklist(FleetPalette p) {
    final cl = _meta?.checklist;
    if (cl == null || cl.items.isEmpty || _version != 'current') {
      return const SizedBox.shrink();
    }
    final canEdit = _meta?.editable == true &&
        (_meta?.currentSha256?.isNotEmpty ?? false) &&
        !_togglingChecklist;
    return Container(
      key: const Key('review_interactive_checklist'),
      margin: const EdgeInsets.fromLTRB(12, 8, 12, 4),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(
          color: cl.isComplete
              ? p.signalGreen.withValues(alpha: 0.45)
              : p.border,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                cl.isComplete
                    ? Icons.check_circle_rounded
                    : Icons.checklist_rounded,
                size: 15,
                color: cl.isComplete ? p.signalGreen : p.signalViolet,
              ),
              const SizedBox(width: 6),
              Text(
                'Checklist (${cl.done}/${cl.total})',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                  color: p.textPrimary,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(999),
                  child: LinearProgressIndicator(
                    value: cl.progress,
                    minHeight: 4,
                    backgroundColor: p.border,
                    valueColor: AlwaysStoppedAnimation<Color>(p.signalGreen),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Material(
            type: MaterialType.transparency,
            child: Column(
              children: cl.items
                  .map(
                    (entry) => CheckboxListTile(
                      key: Key('checklist_item_${entry.lineIndex}'),
                      dense: true,
                      visualDensity: const VisualDensity(
                        horizontal: -4,
                        vertical: -4,
                      ),
                      contentPadding: EdgeInsets.only(left: entry.indent * 6.0),
                      controlAffinity: ListTileControlAffinity.leading,
                      value: entry.checked,
                      onChanged: canEdit
                          ? (val) {
                              if (val != null) _toggleChecklistItem(entry, val);
                            }
                          : null,
                      title: Text(
                        entry.text,
                        style: TextStyle(
                          fontSize: 12.5,
                          color: entry.checked ? p.textTertiary : p.textPrimary,
                          decoration: entry.checked
                              ? TextDecoration.lineThrough
                              : null,
                        ),
                      ),
                    ),
                  )
                  .toList(growable: false),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildArtifactPane(
    BuildContext context,
    FleetPalette p, {
    required bool isWide,
  }) {
    final item = _liveItem;
    final drafts = widget.store.draftAnnotationsFor(item.id);

    if (!item.hasDetail) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(
            'No detail artifact attached to this escalation.',
            style: TextStyle(fontSize: 13, color: p.textTertiary),
          ),
        ),
      );
    }

    Widget body;
    if (_loading) {
      body = const Center(child: CircularProgressIndicator());
    } else if (_error != null) {
      body = Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.error_outline, size: 36, color: p.signalRed),
              const SizedBox(height: 10),
              Text(
                _error!,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, color: p.textSecondary),
              ),
              const SizedBox(height: 14),
              LinearButton(
                label: 'Retry',
                compact: true,
                onPressed: () => _loadArtifact(version: _version),
              ),
            ],
          ),
        ),
      );
    } else if (_content == null) {
      body = const SizedBox.shrink();
    } else if (_content!.isImage && _content!.bytes != null) {
      body = _ImagePinAnnotatorView(
        bytes: _content!.bytes!,
        filename: _meta?.filename ?? _content!.filename ?? 'image',
        pins: drafts.where((d) => d.isImagePin).toList(growable: false),
        pinDraftPct: _pinDraftPct,
        activePinId: _activePinId,
        onTapImage: item.isClaimable
            ? (pct) {
                HapticFeedback.selectionClick();
                setState(() {
                  _pinDraftPct = pct;
                  _activePinId = null;
                  _annNoteController.clear();
                });
              }
            : null,
        onTapPin: (ann) {
          HapticFeedback.selectionClick();
          setState(() {
            _activePinId = _activePinId == ann.id ? null : ann.id;
            _pinDraftPct = null;
          });
        },
        onRemovePin: (annId) {
          widget.store.removeDraftAnnotation(item.id, annId);
          if (_activePinId == annId) {
            setState(() => _activePinId = null);
          }
        },
      );
    } else if (_guided != null && _guidedMode == 'guided') {
      body = _GuidedReviewView(
        guided: _guided!,
        drafts: drafts,
        selectedFile: _selFile,
        selectedStart: _selStart,
        selectedEnd: _selEnd,
        canAnnotate: item.isClaimable,
        onTapLine: _onTapLine,
      );
    } else if (_content!.isHtml) {
      if (widget.webViewBuilder != null) {
        body = widget.webViewBuilder!(_content!.content);
      } else if (_webController != null) {
        body = WebViewWidget(controller: _webController!);
      } else {
        body = const SizedBox.shrink();
      }
    } else {
      final filename = _meta?.filename ?? _content!.filename ?? 'artifact';
      final isDiff = _meta?.isDiff == true ||
          filename.endsWith('.diff') ||
          filename.endsWith('.patch');
      final lines = _content!.content.replaceAll('\r\n', '\n').split('\n');
      body = _LineAnnotatableCodeView(
        filename: filename,
        lines: lines,
        startLineNum: 1,
        isDiff: isDiff,
        drafts: drafts,
        selectedFile: _selFile,
        selectedStart: _selStart,
        selectedEnd: _selEnd,
        canAnnotate: item.isClaimable,
        onTapLine: (lineNum) => _onTapLine(
          filename: filename,
          lineNumber: lineNum,
          allLines: lines,
          startLineNum: 1,
        ),
      );
    }

    final showLineComposer = _selStart != null && item.isClaimable;
    final showPinComposer = _pinDraftPct != null && item.isClaimable;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _buildStaleBanner(p),
        _buildArtifactToolbar(p),
        _buildInteractiveChecklist(p),
        Expanded(child: body),
        if (showLineComposer) _buildLineComposerBar(p),
        if (showPinComposer) _buildPinComposerBar(p),
        if (!isWide && !showLineComposer && !showPinComposer && item.isClaimable)
          _buildMobileDecisionBar(p, drafts.length),
      ],
    );
  }

  Widget _buildLineComposerBar(FleetPalette p) {
    final rangeLabel = (_selEnd != null && _selEnd != _selStart)
        ? 'L$_selStart–L$_selEnd'
        : 'L$_selStart';
    return Container(
      key: const Key('review_line_composer'),
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
      decoration: BoxDecoration(
        color: p.surfaceRaised,
        border: Border(top: BorderSide(color: p.border)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: p.signalAmber.withValues(alpha: 0.16),
                  borderRadius: BorderRadius.circular(5),
                ),
                child: Text(
                  '${_selFile ?? 'line'}:$rangeLabel',
                  style: TextStyle(
                    fontFamily: FleetTheme.monoFont,
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: p.signalAmber,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Tap another line to extend range',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 11, color: p.textTertiary),
                ),
              ),
              GestureDetector(
                onTap: () => setState(_clearAnnotationDraft),
                child: Icon(Icons.close_rounded, size: 17, color: p.textTertiary),
              ),
            ],
          ),
          const SizedBox(height: 7),
          Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('review_line_ann_input'),
                  controller: _annNoteController,
                  autofocus: true,
                  minLines: 1,
                  maxLines: 3,
                  style: TextStyle(fontSize: 13, color: p.textPrimary),
                  decoration: const InputDecoration(
                    hintText: 'Add inline comment on selected lines...',
                    isDense: true,
                  ),
                  onSubmitted: (_) => _commitLineAnnotation(),
                ),
              ),
              const SizedBox(width: 8),
              LinearButton(
                key: const Key('review_line_ann_submit'),
                label: 'Add',
                compact: true,
                onPressed: _commitLineAnnotation,
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildPinComposerBar(FleetPalette p) {
    final pct = _pinDraftPct!;
    return Container(
      key: const Key('review_pin_composer'),
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
      decoration: BoxDecoration(
        color: p.surfaceRaised,
        border: Border(top: BorderSide(color: p.border)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              Icon(Icons.push_pin_rounded, size: 14, color: p.signalViolet),
              const SizedBox(width: 6),
              Text(
                'Pin at (${pct.dx.toStringAsFixed(1)}%, ${pct.dy.toStringAsFixed(1)}%)',
                style: TextStyle(
                  fontFamily: FleetTheme.monoFont,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  color: p.signalViolet,
                ),
              ),
              const Spacer(),
              GestureDetector(
                onTap: () => setState(_clearAnnotationDraft),
                child: Icon(Icons.close_rounded, size: 17, color: p.textTertiary),
              ),
            ],
          ),
          const SizedBox(height: 7),
          Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('review_pin_ann_input'),
                  controller: _annNoteController,
                  autofocus: true,
                  minLines: 1,
                  maxLines: 3,
                  style: TextStyle(fontSize: 13, color: p.textPrimary),
                  decoration: const InputDecoration(
                    hintText: 'Describe what needs attention at this pin...',
                    isDense: true,
                  ),
                  onSubmitted: (_) => _commitPinAnnotation(),
                ),
              ),
              const SizedBox(width: 8),
              LinearButton(
                key: const Key('review_pin_ann_submit'),
                label: 'Pin',
                compact: true,
                onPressed: _commitPinAnnotation,
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildMobileDecisionBar(FleetPalette p, int draftCount) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
      decoration: BoxDecoration(
        color: p.surface,
        border: Border(top: BorderSide(color: p.border)),
      ),
      child: SafeArea(
        top: false,
        child: Row(
          children: [
            Expanded(
              child: Text(
                draftCount > 0
                    ? '$draftCount draft ${draftCount == 1 ? 'annotation' : 'annotations'} ready'
                    : 'Tap any line or image point to annotate',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontSize: 12,
                  color: draftCount > 0 ? p.signalAmber : p.textTertiary,
                  fontWeight: draftCount > 0 ? FontWeight.w500 : FontWeight.w400,
                ),
              ),
            ),
            const SizedBox(width: 10),
            LinearButton(
              key: const Key('review_go_decision_btn'),
              label: draftCount > 0 ? 'Decide ($draftCount)' : 'Decide',
              icon: Icons.arrow_forward_rounded,
              compact: true,
              onPressed: () {
                HapticFeedback.selectionClick();
                setState(() => _mobileTab = 1);
              },
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildDecisionPane(BuildContext context, FleetPalette p) {
    final item = _liveItem;
    final drafts = widget.store.draftAnnotationsFor(item.id);
    final pendingAnswer = _pendingAnswer(item);
    final canSendAnswer = pendingAnswer.isNotEmpty || drafts.isNotEmpty;
    final canSendDiscuss =
        _replyController.text.trim().isNotEmpty || drafts.isNotEmpty;

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 32),
      children: [
        // Meta row
        Wrap(
          spacing: 8,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
              decoration: BoxDecoration(
                color: p.signalAmber.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(5),
              ),
              child: Text(
                item.station.replaceAll('_', ' '),
                style: TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  color: p.signalAmber,
                ),
              ),
            ),
            if (item.missionTicket != null || item.isMissionless)
              Text(
                item.missionTicket ?? item.title ?? 'Coordinator',
                style: TextStyle(
                  fontFamily: FleetTheme.monoFont,
                  fontSize: 11.5,
                  color: p.textSecondary,
                ),
              ),
            if (item.machineName != null)
              Text(
                item.machineName!,
                style: TextStyle(fontSize: 11.5, color: p.textTertiary),
              ),
          ],
        ),
        const SizedBox(height: 10),
        Text(
          item.question,
          style: TextStyle(
            fontSize: 15,
            fontWeight: FontWeight.w600,
            height: 1.4,
            letterSpacing: -0.2,
            color: p.textPrimary,
          ),
        ),
        if (item.missionTitle != null && item.missionTitle!.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(
            item.missionTitle!,
            style: TextStyle(fontSize: 12.5, color: p.textTertiary),
          ),
        ],

        // Early choices, or structured / visual options
        if (item.choices.isNotEmpty) ...[
          const SizedBox(height: 14),
          EarlyChoicesList(
            choices: item.choices,
            picked: _pickedChoices,
            enabled: item.isClaimable,
            onPick: (id, answer) =>
                setState(() => _pickedChoices[id] = answer),
          ),
        ] else if (item.structuredOptions.isNotEmpty) ...[
          const SizedBox(height: 14),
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
          const SizedBox(height: 10),
          Text(
            'Recommended: ${item.recommendation!}',
            style: TextStyle(
              fontSize: 12.5,
              fontWeight: FontWeight.w500,
              color: p.signalGreen,
            ),
          ),
        ],

        // Draft annotations queue
        if (drafts.isNotEmpty) ...[
          const SizedBox(height: 14),
          DraftAnnotationsList(
            annotations: drafts,
            onRemove: (id) => widget.store.removeDraftAnnotation(item.id, id),
            onClearAll: () => widget.store.clearDraftAnnotations(item.id),
          ),
        ],

        // Existing answer (if resolved)
        if (item.answerText != null && item.answerText!.isNotEmpty) ...[
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.all(11),
            decoration: BoxDecoration(
              color: p.signalGreen.withValues(alpha: 0.08),
              borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
              border: Border.all(color: p.signalGreen.withValues(alpha: 0.28)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Answered',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: p.signalGreen,
                  ),
                ),
                const SizedBox(height: 3),
                Text(
                  item.answerText!,
                  style: TextStyle(fontSize: 13, color: p.textPrimary),
                ),
                if (item.answerAnnotations.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  for (final ann in item.answerAnnotations)
                    Padding(
                      padding: const EdgeInsets.only(top: 3),
                      child: Text(
                        '• ${ann.locationLabel}: ${ann.comment}',
                        style: TextStyle(fontSize: 11.5, color: p.textSecondary),
                      ),
                    ),
                ],
              ],
            ),
          ),
        ],

        // Discussion thread
        if (item.discussion.isNotEmpty || item.discussing) ...[
          const SizedBox(height: 16),
          LinearSectionHeader(
            title: 'Discussion',
            count: item.discussion.length,
          ),
          EscalationThreadList(
            messages: item.discussion,
            discussing: item.discussing,
          ),
        ],

        // Reply composer + actions
        if (item.isClaimable) ...[
          const SizedBox(height: 16),
          TextField(
            key: const Key('review_reply_input'),
            controller: _replyController,
            minLines: 2,
            maxLines: 5,
            style: TextStyle(fontSize: 13.5, color: p.textPrimary),
            decoration: InputDecoration(
              hintText: drafts.isNotEmpty
                  ? 'Optional summary (your ${drafts.length} annotation(s) will be attached)...'
                  : 'Write a custom answer or follow-up question...',
            ),
            onChanged: (_) => setState(() {}),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              LinearButton(
                key: const Key('review_answer_btn'),
                label: item.choices.isNotEmpty
                    ? 'Save choices'
                    : drafts.isNotEmpty
                    ? 'Send Answer (+${drafts.length})'
                    : (pendingAnswer.isNotEmpty &&
                            _replyController.text.trim().isEmpty &&
                            pendingAnswer.length <= 20
                        ? pendingAnswer
                        : 'Send Answer'),
                onPressed: widget.store.actionBusy || !canSendAnswer
                    ? null
                    : _sendAnswer,
              ),
              LinearButton(
                key: const Key('review_discuss_btn'),
                label: drafts.isNotEmpty
                    ? 'Discuss (+${drafts.length})'
                    : 'Discuss',
                variant: LinearButtonVariant.secondary,
                onPressed: widget.store.actionBusy || !canSendDiscuss
                    ? null
                    : _sendDiscuss,
              ),
              LinearButton(
                key: const Key('review_close_btn'),
                label: 'Close',
                variant: LinearButtonVariant.ghost,
                onPressed: widget.store.actionBusy ? null : _closeEscalation,
              ),
            ],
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
        final item = _liveItem;
        final p = FleetPalette.of(context);
        final drafts = widget.store.draftAnnotationsFor(item.id);
        final title = item.missionTicket ??
            (item.isMissionless ? (item.title ?? 'Coordinator') : item.station.replaceAll('_', ' '));

        return LayoutBuilder(
          builder: (context, constraints) {
            final isWide =
                constraints.maxWidth >= FleetTheme.twoColumnBreakpoint;

            return Scaffold(
              appBar: AppBar(
                title: Text(title),
                actions: [
                  if (isWide && item.hasDetail)
                    LinearButton(
                      key: const Key('review_fullscreen_toggle'),
                      label: _fullscreenArtifact ? 'Show decision' : 'Fullscreen',
                      icon: _fullscreenArtifact
                          ? Icons.vertical_split_rounded
                          : Icons.fullscreen_rounded,
                      variant: LinearButtonVariant.secondary,
                      compact: true,
                      onPressed: () {
                        HapticFeedback.selectionClick();
                        setState(
                          () => _fullscreenArtifact = !_fullscreenArtifact,
                        );
                      },
                    ),
                  if (item.hasDetail)
                    IconButton(
                      tooltip: 'Reload artifact',
                      onPressed: _loading
                          ? null
                          : () => _loadArtifact(version: _version),
                      icon: const Icon(Icons.refresh_rounded, size: 19),
                    ),
                  const SizedBox(width: 6),
                ],
                bottom: !isWide && item.hasDetail
                    ? PreferredSize(
                        preferredSize: const Size.fromHeight(44),
                        child: Padding(
                          padding: const EdgeInsets.fromLTRB(14, 0, 14, 8),
                          child: Row(
                            children: [
                              Expanded(
                                child: _MobileReviewTabButton(
                                  key: const Key('review_tab_artifact'),
                                  label: 'Artifact',
                                  selected: _mobileTab == 0,
                                  onTap: () {
                                    HapticFeedback.selectionClick();
                                    setState(() => _mobileTab = 0);
                                  },
                                ),
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: _MobileReviewTabButton(
                                  key: const Key('review_tab_decision'),
                                  label: drafts.isNotEmpty
                                      ? 'Decision (${drafts.length})'
                                      : 'Decision',
                                  selected: _mobileTab == 1,
                                  highlightBadge: drafts.isNotEmpty,
                                  onTap: () {
                                    HapticFeedback.selectionClick();
                                    setState(() => _mobileTab = 1);
                                  },
                                ),
                              ),
                            ],
                          ),
                        ),
                      )
                    : null,
              ),
              body: isWide
                  ? Row(
                      children: [
                        if (item.hasDetail)
                          Expanded(
                            flex: 7,
                            child: _buildArtifactPane(
                              context,
                              p,
                              isWide: true,
                            ),
                          ),
                        if (item.hasDetail && !_fullscreenArtifact)
                          VerticalDivider(width: 1, color: p.border),
                        if (!_fullscreenArtifact || !item.hasDetail)
                          SizedBox(
                            width: item.hasDetail
                                ? (constraints.maxWidth * 0.36).clamp(320, 440)
                                : constraints.maxWidth,
                            child: _buildDecisionPane(context, p),
                          ),
                      ],
                    )
                  : (!item.hasDetail || _mobileTab == 1)
                      ? _buildDecisionPane(context, p)
                      : _buildArtifactPane(context, p, isWide: false),
            );
          },
        );
      },
    );
  }
}

class _MobileReviewTabButton extends StatelessWidget {
  const _MobileReviewTabButton({
    super.key,
    required this.label,
    required this.selected,
    required this.onTap,
    this.highlightBadge = false,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;
  final bool highlightBadge;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return GestureDetector(
      onTap: onTap,
      child: Container(
        height: 34,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: selected ? p.primaryBg : p.surface,
          borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
          border: Border.all(
            color: selected
                ? p.primaryBg
                : highlightBadge
                    ? p.signalAmber.withValues(alpha: 0.45)
                    : p.border,
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 12.5,
            fontWeight: FontWeight.w600,
            color: selected
                ? p.primaryFg
                : highlightBadge
                    ? p.signalAmber
                    : p.textSecondary,
          ),
        ),
      ),
    );
  }
}

class _VersionToggle extends StatelessWidget {
  const _VersionToggle({
    required this.version,
    required this.liveExists,
    required this.onSelect,
  });

  final String version;
  final bool liveExists;
  final ValueChanged<String> onSelect;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      decoration: BoxDecoration(
        color: p.surfaceRecessed,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: p.border),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          _VersionChip(
            key: const Key('review_ver_sent'),
            label: 'Sent',
            active: version == 'sent',
            enabled: true,
            onTap: () => onSelect('sent'),
          ),
          _VersionChip(
            key: const Key('review_ver_current'),
            label: 'Current',
            active: version == 'current',
            enabled: liveExists,
            onTap: () => onSelect('current'),
          ),
        ],
      ),
    );
  }
}

class _VersionChip extends StatelessWidget {
  const _VersionChip({
    super.key,
    required this.label,
    required this.active,
    required this.enabled,
    required this.onTap,
  });

  final String label;
  final bool active;
  final bool enabled;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return GestureDetector(
      onTap: enabled ? onTap : null,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: active ? p.primaryBg : Colors.transparent,
          borderRadius: BorderRadius.circular(5),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 11,
            fontWeight: FontWeight.w600,
            color: !enabled
                ? p.textTertiary.withValues(alpha: 0.45)
                : active
                    ? p.primaryFg
                    : p.textSecondary,
          ),
        ),
      ),
    );
  }
}

class _SmallSegment extends StatelessWidget {
  const _SmallSegment({
    required this.options,
    required this.selected,
    required this.onSelect,
  });

  final List<(String, String)> options;
  final String selected;
  final ValueChanged<String> onSelect;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      decoration: BoxDecoration(
        color: p.surfaceRecessed,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: p.border),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final (key, label) in options)
            GestureDetector(
              key: Key('review_mode_$key'),
              onTap: () => onSelect(key),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: selected == key ? p.primaryBg : Colors.transparent,
                  borderRadius: BorderRadius.circular(5),
                ),
                child: Text(
                  label,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: selected == key ? p.primaryFg : p.textSecondary,
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// Line-numbered text/diff/markdown viewer where tapping any line starts or
/// extends a line-anchored annotation range.
class _LineAnnotatableCodeView extends StatelessWidget {
  const _LineAnnotatableCodeView({
    required this.filename,
    required this.lines,
    required this.startLineNum,
    required this.isDiff,
    required this.drafts,
    required this.selectedFile,
    required this.selectedStart,
    required this.selectedEnd,
    required this.canAnnotate,
    required this.onTapLine,
    this.shrinkWrap = false,
  });

  final String filename;
  final List<String> lines;
  final int startLineNum;
  final bool isDiff;
  final List<DraftAnnotation> drafts;
  final String? selectedFile;
  final int? selectedStart;
  final int? selectedEnd;
  final bool canAnnotate;
  final ValueChanged<int> onTapLine;
  final bool shrinkWrap;

  bool _isLineSelected(int lineNum) {
    if (selectedFile != filename || selectedStart == null) return false;
    final end = selectedEnd ?? selectedStart!;
    return lineNum >= selectedStart! && lineNum <= end;
  }

  int _draftCountForLine(int lineNum) {
    var count = 0;
    for (final d in drafts) {
      if (!d.isLine) continue;
      if (d.file != null && d.file != filename) continue;
      final s = d.lineStart;
      final e = d.lineEnd ?? s;
      if (s != null && e != null && lineNum >= s && lineNum <= e) {
        count++;
      }
    }
    return count;
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);

    Widget buildRow(int index) {
      final lineNum = startLineNum + index;
      final text = lines[index];
      final selected = _isLineSelected(lineNum);
      final annCount = _draftCountForLine(lineNum);

      Color? bg;
      Color textColor = p.textPrimary;
      if (selected) {
        bg = p.signalAmber.withValues(alpha: 0.18);
      } else if (isDiff) {
        if (text.startsWith('+') && !text.startsWith('+++')) {
          bg = p.signalGreen.withValues(alpha: 0.10);
          textColor = p.signalGreen;
        } else if (text.startsWith('-') && !text.startsWith('---')) {
          bg = p.signalRed.withValues(alpha: 0.10);
          textColor = p.signalRed;
        } else if (text.startsWith('@@')) {
          bg = p.signalViolet.withValues(alpha: 0.10);
          textColor = p.signalViolet;
        }
      }

      return InkWell(
        key: Key('code_line_${filename}_$lineNum'),
        onTap: canAnnotate ? () => onTapLine(lineNum) : null,
        child: Container(
          color: bg,
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: 38,
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.end,
                  children: [
                    if (annCount > 0)
                      Padding(
                        padding: const EdgeInsets.only(right: 3),
                        child: StatusDot(color: p.signalAmber, size: 5.5),
                      ),
                    Text(
                      '$lineNum',
                      style: TextStyle(
                        fontFamily: FleetTheme.monoFont,
                        fontSize: 11,
                        color: selected ? p.signalAmber : p.textTertiary,
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  text.isEmpty ? ' ' : text,
                  style: TextStyle(
                    fontFamily: FleetTheme.monoFont,
                    fontSize: 12,
                    height: 1.45,
                    color: textColor,
                  ),
                ),
              ),
            ],
          ),
        ),
      );
    }

    if (shrinkWrap) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (var i = 0; i < lines.length; i++) buildRow(i),
        ],
      );
    }

    return Scrollbar(
      child: ListView.builder(
        padding: const EdgeInsets.symmetric(vertical: 8),
        itemCount: lines.length,
        itemBuilder: (_, index) => buildRow(index),
      ),
    );
  }
}

/// Interactive image viewer supporting tap-to-drop numbered image pin
/// annotations (`x_pct`, `y_pct`) and fullscreen pinch-to-zoom lightbox.
class _ImagePinAnnotatorView extends StatelessWidget {
  const _ImagePinAnnotatorView({
    required this.bytes,
    required this.filename,
    required this.pins,
    required this.pinDraftPct,
    required this.activePinId,
    required this.onTapImage,
    required this.onTapPin,
    required this.onRemovePin,
  });

  final Uint8List bytes;
  final String filename;
  final List<DraftAnnotation> pins;
  final Offset? pinDraftPct;
  final String? activePinId;
  final ValueChanged<Offset>? onTapImage;
  final ValueChanged<DraftAnnotation> onTapPin;
  final ValueChanged<String> onRemovePin;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    DraftAnnotation? activePin;
    for (final pin in pins) {
      if (pin.id == activePinId) {
        activePin = pin;
        break;
      }
    }

    return SingleChildScrollView(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  onTapImage != null
                      ? 'Tap anywhere on the image to drop a numbered pin.'
                      : 'Image artifact preview',
                  style: TextStyle(fontSize: 12, color: p.textTertiary),
                ),
              ),
              LinearButton(
                label: 'Zoom',
                icon: Icons.zoom_in_rounded,
                variant: LinearButtonVariant.ghost,
                compact: true,
                onPressed: () => showImageLightbox(
                  context,
                  bytes: bytes,
                  title: filename,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Container(
            decoration: BoxDecoration(
              color: p.surfaceRecessed,
              borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
              border: Border.all(color: p.border),
            ),
            clipBehavior: Clip.antiAlias,
            child: LayoutBuilder(
              builder: (context, constraints) {
                return GestureDetector(
                  key: const Key('review_image_pin_stage'),
                  behavior: HitTestBehavior.opaque,
                  onTapUp: onTapImage == null
                      ? null
                      : (details) {
                          final box =
                              context.findRenderObject() as RenderBox?;
                          if (box == null ||
                              box.size.width <= 0 ||
                              box.size.height <= 0) {
                            return;
                          }
                          final local = details.localPosition;
                          final xPct = (local.dx / box.size.width * 100)
                              .clamp(0.0, 100.0);
                          final yPct = (local.dy / box.size.height * 100)
                              .clamp(0.0, 100.0);
                          onTapImage!(Offset(xPct, yPct));
                        },
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minHeight: 160),
                    child: Stack(
                      alignment: Alignment.center,
                      children: [
                        Image.memory(
                          bytes,
                          width: constraints.maxWidth,
                          fit: BoxFit.contain,
                        errorBuilder: (context, error, stack) => SizedBox(
                          height: 220,
                          child: Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  Icons.broken_image_outlined,
                                  size: 36,
                                  color: p.textTertiary,
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  'Unable to decode image',
                                  style: TextStyle(
                                    fontSize: 12.5,
                                    color: p.textTertiary,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                      Positioned.fill(
                        child: LayoutBuilder(
                          builder: (ctx, stage) {
                            return Stack(
                              children: [
                                for (final pin in pins)
                                  if (pin.xPct != null && pin.yPct != null)
                                    Positioned(
                                      left: (pin.xPct! / 100 * stage.maxWidth - 13)
                                          .clamp(0, stage.maxWidth - 26),
                                      top: (pin.yPct! / 100 * stage.maxHeight - 13)
                                          .clamp(0, stage.maxHeight - 26),
                                      child: GestureDetector(
                                        key: Key('image_pin_marker_${pin.pin}'),
                                        onTap: () => onTapPin(pin),
                                        child: Container(
                                          width: 26,
                                          height: 26,
                                          alignment: Alignment.center,
                                          decoration: BoxDecoration(
                                            shape: BoxShape.circle,
                                            color: pin.id == activePinId
                                                ? p.signalAmber
                                                : p.signalViolet,
                                            border: Border.all(
                                              color: Colors.white,
                                              width: 2,
                                            ),
                                            boxShadow: [
                                              BoxShadow(
                                                color: Colors.black
                                                    .withValues(alpha: 0.35),
                                                blurRadius: 6,
                                              ),
                                            ],
                                          ),
                                          child: Text(
                                            '${pin.pin ?? 1}',
                                            style: const TextStyle(
                                              fontSize: 11,
                                              fontWeight: FontWeight.w700,
                                              color: Colors.white,
                                            ),
                                          ),
                                        ),
                                      ),
                                    ),
                                if (pinDraftPct != null)
                                  Positioned(
                                    left: (pinDraftPct!.dx /
                                                100 *
                                                stage.maxWidth -
                                            13)
                                        .clamp(0, stage.maxWidth - 26),
                                    top: (pinDraftPct!.dy /
                                                100 *
                                                stage.maxHeight -
                                            13)
                                        .clamp(0, stage.maxHeight - 26),
                                    child: Container(
                                      width: 26,
                                      height: 26,
                                      alignment: Alignment.center,
                                      decoration: BoxDecoration(
                                        shape: BoxShape.circle,
                                        color: p.signalAmber,
                                        border: Border.all(
                                          color: Colors.white,
                                          width: 2,
                                        ),
                                      ),
                                      child: const Icon(
                                        Icons.add_rounded,
                                        size: 15,
                                        color: Colors.black,
                                      ),
                                    ),
                                  ),
                              ],
                            );
                          },
                        ),
                      ),
                    ],
                  ),
                  ),
                );
              },
            ),
          ),
          if (activePin != null) ...[
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.fromLTRB(12, 9, 8, 9),
              decoration: BoxDecoration(
                color: p.surfaceRaised,
                borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                border: Border.all(color: p.border),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          activePin.locationLabel,
                          style: TextStyle(
                            fontFamily: FleetTheme.monoFont,
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: p.signalViolet,
                          ),
                        ),
                        const SizedBox(height: 3),
                        Text(
                          activePin.comment,
                          style: TextStyle(fontSize: 13, color: p.textPrimary),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: 'Remove pin',
                    visualDensity: VisualDensity.compact,
                    onPressed: () => onRemovePin(activePin!.id),
                    icon: Icon(
                      Icons.delete_outline_rounded,
                      size: 17,
                      color: p.signalRed,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// Guided Review walkthrough viewer (`guided_review.json`) with coverage
/// verification banner, collapsible sections, per-file walkthrough notes,
/// and line-annotatable unified diff hunks.
class _GuidedReviewView extends StatelessWidget {
  const _GuidedReviewView({
    required this.guided,
    required this.drafts,
    required this.selectedFile,
    required this.selectedStart,
    required this.selectedEnd,
    required this.canAnnotate,
    required this.onTapLine,
  });

  final GuidedReviewResponse guided;
  final List<DraftAnnotation> drafts;
  final String? selectedFile;
  final int? selectedStart;
  final int? selectedEnd;
  final bool canAnnotate;
  final void Function({
    required String filename,
    required int lineNumber,
    required List<String> allLines,
    required int startLineNum,
  }) onTapLine;

  Color _statusColor(FleetPalette p, String? status) {
    switch ((status ?? '').toLowerCase()) {
      case 'added':
        return p.signalGreen;
      case 'deleted':
        return p.signalRed;
      case 'renamed':
        return p.signalViolet;
      default:
        return p.signalAmber;
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final cov = guided.coverage;
    final verified = cov.verified && guided.diffFound;

    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 28),
      children: [
        // Coverage verification banner
        Container(
          key: const Key('guided_review_coverage_banner'),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
          decoration: BoxDecoration(
            color: (verified ? p.signalGreen : p.signalAmber)
                .withValues(alpha: 0.10),
            borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
            border: Border.all(
              color: (verified ? p.signalGreen : p.signalAmber)
                  .withValues(alpha: 0.35),
            ),
          ),
          child: Row(
            children: [
              Icon(
                verified
                    ? Icons.verified_outlined
                    : Icons.warning_amber_rounded,
                size: 16,
                color: verified ? p.signalGreen : p.signalAmber,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  !guided.diffFound
                      ? 'Diff file not found — showing walkthrough outline only.'
                      : verified
                          ? 'Verified · ${cov.coveredFiles.length}/${cov.totalDiffFiles} diff files covered'
                          : '${cov.coveredFiles.length}/${cov.totalDiffFiles} covered · '
                              '${cov.uncoveredFiles.length} uncovered'
                              '${cov.unknownFiles.isNotEmpty ? ' · ${cov.unknownFiles.length} unknown' : ''}',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: p.textPrimary,
                  ),
                ),
              ),
            ],
          ),
        ),

        if (guided.title != null || guided.summary != null) ...[
          const SizedBox(height: 12),
          if (guided.title != null)
            Text(
              guided.title!,
              style: TextStyle(
                fontSize: 15,
                fontWeight: FontWeight.w600,
                color: p.textPrimary,
              ),
            ),
          if (guided.summary != null) ...[
            const SizedBox(height: 4),
            Text(
              guided.summary!,
              style: TextStyle(
                fontSize: 12.5,
                height: 1.4,
                color: p.textSecondary,
              ),
            ),
          ],
        ],

        const SizedBox(height: 12),
        for (var i = 0; i < cov.sections.length; i++) ...[
          if (i > 0) const SizedBox(height: 10),
          _GuidedSectionCard(
            section: cov.sections[i],
            drafts: drafts,
            selectedFile: selectedFile,
            selectedStart: selectedStart,
            selectedEnd: selectedEnd,
            canAnnotate: canAnnotate,
            statusColor: (s) => _statusColor(p, s),
            onTapLine: onTapLine,
          ),
        ],

        if (cov.uncoveredDiffs.isNotEmpty) ...[
          const SizedBox(height: 16),
          LinearSectionHeader(
            title: 'Uncovered Diff Files',
            count: cov.uncoveredDiffs.length,
          ),
          for (final file in cov.uncoveredDiffs) ...[
            const SizedBox(height: 8),
            _GuidedFileDiffCard(
              path: file.path,
              status: file.status,
              note: 'Not included in the guided walkthrough sections.',
              hunks: file.hunks,
              drafts: drafts,
              selectedFile: selectedFile,
              selectedStart: selectedStart,
              selectedEnd: selectedEnd,
              canAnnotate: canAnnotate,
              statusColor: _statusColor(p, file.status),
              onTapLine: onTapLine,
            ),
          ],
        ],
      ],
    );
  }
}

class _GuidedSectionCard extends StatefulWidget {
  const _GuidedSectionCard({
    required this.section,
    required this.drafts,
    required this.selectedFile,
    required this.selectedStart,
    required this.selectedEnd,
    required this.canAnnotate,
    required this.statusColor,
    required this.onTapLine,
  });

  final GuidedReviewSection section;
  final List<DraftAnnotation> drafts;
  final String? selectedFile;
  final int? selectedStart;
  final int? selectedEnd;
  final bool canAnnotate;
  final Color Function(String? status) statusColor;
  final void Function({
    required String filename,
    required int lineNumber,
    required List<String> allLines,
    required int startLineNum,
  }) onTapLine;

  @override
  State<_GuidedSectionCard> createState() => _GuidedSectionCardState();
}

class _GuidedSectionCardState extends State<_GuidedSectionCard> {
  bool _expanded = true;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final sec = widget.section;

    return Container(
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.border),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            onTap: () => setState(() => _expanded = !_expanded),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          sec.title,
                          style: TextStyle(
                            fontSize: 13.5,
                            fontWeight: FontWeight.w600,
                            color: p.textPrimary,
                          ),
                        ),
                        if (sec.summary.isNotEmpty) ...[
                          const SizedBox(height: 2),
                          Text(
                            sec.summary,
                            style: TextStyle(
                              fontSize: 12,
                              height: 1.35,
                              color: p.textSecondary,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    '${sec.files.length} ${sec.files.length == 1 ? 'file' : 'files'}',
                    style: TextStyle(
                      fontSize: 11,
                      color: p.textTertiary,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                  const SizedBox(width: 4),
                  Icon(
                    _expanded
                        ? Icons.expand_less_rounded
                        : Icons.expand_more_rounded,
                    size: 18,
                    color: p.textTertiary,
                  ),
                ],
              ),
            ),
          ),
          if (_expanded) ...[
            Divider(height: 1, color: p.borderSubtle),
            Padding(
              padding: const EdgeInsets.all(10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (var i = 0; i < sec.files.length; i++) ...[
                    if (i > 0) const SizedBox(height: 8),
                    _GuidedFileDiffCard(
                      path: sec.files[i].path,
                      status: sec.files[i].status,
                      note: sec.files[i].note,
                      hunks: sec.files[i].hunksData,
                      drafts: widget.drafts,
                      selectedFile: widget.selectedFile,
                      selectedStart: widget.selectedStart,
                      selectedEnd: widget.selectedEnd,
                      canAnnotate: widget.canAnnotate,
                      statusColor: widget.statusColor(sec.files[i].status),
                      onTapLine: widget.onTapLine,
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _GuidedFileDiffCard extends StatelessWidget {
  const _GuidedFileDiffCard({
    required this.path,
    required this.status,
    required this.note,
    required this.hunks,
    required this.drafts,
    required this.selectedFile,
    required this.selectedStart,
    required this.selectedEnd,
    required this.canAnnotate,
    required this.statusColor,
    required this.onTapLine,
  });

  final String path;
  final String? status;
  final String? note;
  final List<DiffHunk> hunks;
  final List<DraftAnnotation> drafts;
  final String? selectedFile;
  final int? selectedStart;
  final int? selectedEnd;
  final bool canAnnotate;
  final Color statusColor;
  final void Function({
    required String filename,
    required int lineNumber,
    required List<String> allLines,
    required int startLineNum,
  }) onTapLine;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      decoration: BoxDecoration(
        color: p.surfaceRecessed,
        borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
        border: Border.all(color: p.borderSubtle),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    path,
                    style: TextStyle(
                      fontFamily: FleetTheme.monoFont,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: p.textPrimary,
                    ),
                  ),
                ),
                if (status != null && status!.isNotEmpty) ...[
                  const SizedBox(width: 8),
                  Text(
                    status!.toUpperCase(),
                    style: TextStyle(
                      fontFamily: FleetTheme.monoFont,
                      fontSize: 10,
                      fontWeight: FontWeight.w600,
                      color: statusColor,
                    ),
                  ),
                ],
              ],
            ),
          ),
          if (note != null && note!.isNotEmpty)
            Container(
              padding: const EdgeInsets.fromLTRB(10, 0, 10, 8),
              child: Text(
                note!,
                style: TextStyle(
                  fontSize: 12,
                  height: 1.35,
                  color: p.textSecondary,
                ),
              ),
            ),
          for (final hunk in hunks) ...[
            Divider(height: 1, color: p.borderSubtle),
            Container(
              color: p.signalViolet.withValues(alpha: 0.08),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              child: Text(
                hunk.header,
                style: TextStyle(
                  fontFamily: FleetTheme.monoFont,
                  fontSize: 11,
                  color: p.signalViolet,
                ),
              ),
            ),
            _LineAnnotatableCodeView(
              filename: path,
              lines: hunk.lines,
              startLineNum: hunk.newStartLine,
              isDiff: true,
              drafts: drafts,
              selectedFile: selectedFile,
              selectedStart: selectedStart,
              selectedEnd: selectedEnd,
              canAnnotate: canAnnotate,
              shrinkWrap: true,
              onTapLine: (lineNum) => onTapLine(
                filename: path,
                lineNumber: lineNum,
                allLines: hunk.lines,
                startLineNum: hunk.newStartLine,
              ),
            ),
          ],
        ],
      ),
    );
  }
}
