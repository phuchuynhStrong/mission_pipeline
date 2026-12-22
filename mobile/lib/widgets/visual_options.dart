import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import 'linear_primitives.dart';
import 'status_badges.dart';

/// Fullscreen pinch-to-zoom lightbox for inspecting option screenshots or
/// image artifacts.
Future<void> showImageLightbox(
  BuildContext context, {
  required Uint8List bytes,
  required String title,
  String? caption,
}) async {
  await showDialog<void>(
    context: context,
    barrierColor: Colors.black.withValues(alpha: 0.88),
    builder: (ctx) {
      return Dialog.fullscreen(
        backgroundColor: Colors.black,
        child: SafeArea(
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 10, 10, 10),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            title,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: 15,
                              fontWeight: FontWeight.w600,
                              color: Colors.white,
                            ),
                          ),
                          if (caption != null && caption.isNotEmpty) ...[
                            const SizedBox(height: 2),
                            Text(
                              caption,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontSize: 12.5,
                                color: Color(0xFFA1A1AA),
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                    IconButton(
                      key: const Key('image_lightbox_close'),
                      tooltip: 'Close',
                      onPressed: () => Navigator.of(ctx).pop(),
                      icon: const Icon(
                        Icons.close_rounded,
                        color: Colors.white,
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: InteractiveViewer(
                  minScale: 0.8,
                  maxScale: 4.5,
                  child: Center(
                    child: Image.memory(
                      bytes,
                      fit: BoxFit.contain,
                      errorBuilder: (context, error, stack) => const Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            Icons.broken_image_outlined,
                            size: 40,
                            color: Color(0xFFA1A1AA),
                          ),
                          SizedBox(height: 8),
                          Text(
                            'Unable to decode image',
                            style: TextStyle(color: Color(0xFFA1A1AA)),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      );
    },
  );
}

/// Renders structured escalation options — either visual image cards (with
/// authenticated thumbnail + tap-to-zoom lightbox) or clean Linear radio rows
/// with optional captions.
class EscalationOptionsList extends StatelessWidget {
  const EscalationOptionsList({
    super.key,
    required this.item,
    required this.store,
    required this.selectedOption,
    required this.onSelect,
    this.enabled = true,
  });

  final EscalationItem item;
  final FleetStore store;
  final String? selectedOption;
  final ValueChanged<String> onSelect;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final opts = item.structuredOptions;
    if (opts.isEmpty) return const SizedBox.shrink();

    if (item.hasVisualOptions) {
      return LayoutBuilder(
        builder: (context, constraints) {
          final twoCol = constraints.maxWidth >= 440 && opts.length > 1;
          if (twoCol) {
            final cardWidth = (constraints.maxWidth - 10) / 2;
            return Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                for (var i = 0; i < opts.length; i++)
                  SizedBox(
                    width: cardWidth,
                    child: _VisualOptionCard(
                      item: item,
                      option: opts[i],
                      index: i,
                      store: store,
                      selected: selectedOption == opts[i].label,
                      recommended: item.recommendation == opts[i].label,
                      enabled: enabled,
                      onSelect: () => onSelect(opts[i].label),
                    ),
                  ),
              ],
            );
          }
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (var i = 0; i < opts.length; i++) ...[
                if (i > 0) const SizedBox(height: 8),
                _VisualOptionCard(
                  item: item,
                  option: opts[i],
                  index: i,
                  store: store,
                  selected: selectedOption == opts[i].label,
                  recommended: item.recommendation == opts[i].label,
                  enabled: enabled,
                  onSelect: () => onSelect(opts[i].label),
                ),
              ],
            ],
          );
        },
      );
    }

    final p = FleetPalette.of(context);
    return LinearGroup(
      children: [
        for (var i = 0; i < opts.length; i++)
          _TextOptionRow(
            option: opts[i],
            selected: selectedOption == opts[i].label,
            recommended: item.recommendation == opts[i].label,
            enabled: enabled,
            palette: p,
            onTap: () {
              HapticFeedback.selectionClick();
              onSelect(opts[i].label);
            },
          ),
      ],
    );
  }
}

/// The open choices of a spec: one group of answers for each choice, with the
/// answer the build uses marked and selected.
class EarlyChoicesList extends StatelessWidget {
  const EarlyChoicesList({
    super.key,
    required this.choices,
    required this.picked,
    required this.onPick,
    this.enabled = true,
  });

  final List<EscalationChoice> choices;
  final Map<String, String> picked;
  final void Function(String id, String answer) onPick;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (i, c) in choices.indexed) ...[
          if (i > 0) const SizedBox(height: 14),
          Text(
            c.topic,
            style: TextStyle(
              fontSize: 13.5,
              fontWeight: FontWeight.w600,
              color: p.textPrimary,
            ),
          ),
          if (c.why.isNotEmpty) ...[
            const SizedBox(height: 2),
            Text(
              c.why,
              style: TextStyle(
                fontSize: 11.5,
                height: 1.35,
                color: p.textTertiary,
              ),
            ),
          ],
          const SizedBox(height: 6),
          LinearGroup(
            children: [
              for (final answer in c.answers)
                _TextOptionRow(
                  option: EscalationOption(label: answer),
                  selected: (picked[c.id] ?? c.marked) == answer,
                  recommended: answer == c.marked,
                  enabled: enabled,
                  palette: p,
                  onTap: () {
                    HapticFeedback.selectionClick();
                    onPick(c.id, answer);
                  },
                ),
            ],
          ),
        ],
      ],
    );
  }
}

class _TextOptionRow extends StatelessWidget {
  const _TextOptionRow({
    required this.option,
    required this.selected,
    required this.recommended,
    required this.enabled,
    required this.palette,
    required this.onTap,
  });

  final EscalationOption option;
  final bool selected;
  final bool recommended;
  final bool enabled;
  final FleetPalette palette;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = palette;
    return Semantics(
      selected: selected,
      inMutuallyExclusiveGroup: true,
      child: InkWell(
        onTap: enabled ? onTap : null,
        child: Container(
          color: selected ? p.surfaceRaised : Colors.transparent,
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: _RadioCircle(selected: selected, palette: p),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      option.label,
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: selected ? FontWeight.w500 : FontWeight.w400,
                        color: selected ? p.textPrimary : p.textSecondary,
                      ),
                    ),
                    if (option.caption != null && option.caption!.isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text(
                        option.caption!,
                        style: TextStyle(
                          fontSize: 11.5,
                          height: 1.35,
                          color: p.textTertiary,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              if (recommended) ...[
                const SizedBox(width: 8),
                Text(
                  'Recommended',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w500,
                    color: p.signalGreen,
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _VisualOptionCard extends StatelessWidget {
  const _VisualOptionCard({
    required this.item,
    required this.option,
    required this.index,
    required this.store,
    required this.selected,
    required this.recommended,
    required this.enabled,
    required this.onSelect,
  });

  final EscalationItem item;
  final EscalationOption option;
  final int index;
  final FleetStore store;
  final bool selected;
  final bool recommended;
  final bool enabled;
  final VoidCallback onSelect;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Material(
      color: selected ? p.surfaceRaised : p.surface,
      borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
      child: InkWell(
        key: Key('visual_opt_${item.id}_$index'),
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        onTap: enabled
            ? () {
                HapticFeedback.selectionClick();
                onSelect();
              }
            : null,
        child: Container(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
            border: Border.all(
              color: selected ? p.textPrimary : p.border,
              width: selected ? 1.4 : 1,
            ),
          ),
          clipBehavior: Clip.antiAlias,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (option.hasImage)
                _OptionImageThumbnail(
                  itemId: item.id,
                  index: index,
                  machineId: item.machineId,
                  label: option.label,
                  caption: option.caption,
                  store: store,
                ),
              Padding(
                padding: const EdgeInsets.fromLTRB(11, 9, 11, 10),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: _RadioCircle(selected: selected, palette: p),
                    ),
                    const SizedBox(width: 9),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  option.label,
                                  style: TextStyle(
                                    fontSize: 13,
                                    fontWeight: selected
                                        ? FontWeight.w600
                                        : FontWeight.w500,
                                    color: p.textPrimary,
                                  ),
                                ),
                              ),
                              if (recommended) ...[
                                const SizedBox(width: 6),
                                Text(
                                  'Rec',
                                  style: TextStyle(
                                    fontSize: 10.5,
                                    fontWeight: FontWeight.w600,
                                    color: p.signalGreen,
                                  ),
                                ),
                              ],
                            ],
                          ),
                          if (option.caption != null &&
                              option.caption!.isNotEmpty) ...[
                            const SizedBox(height: 3),
                            Text(
                              option.caption!,
                              style: TextStyle(
                                fontSize: 11.5,
                                height: 1.35,
                                color: p.textSecondary,
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _OptionImageThumbnail extends StatefulWidget {
  const _OptionImageThumbnail({
    required this.itemId,
    required this.index,
    required this.machineId,
    required this.label,
    required this.caption,
    required this.store,
  });

  final String itemId;
  final int index;
  final String? machineId;
  final String label;
  final String? caption;
  final FleetStore store;

  @override
  State<_OptionImageThumbnail> createState() => _OptionImageThumbnailState();
}

class _OptionImageThumbnailState extends State<_OptionImageThumbnail> {
  Uint8List? _bytes;
  bool _loading = true;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant _OptionImageThumbnail oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.itemId != widget.itemId || oldWidget.index != widget.index) {
      _load();
    }
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _failed = false;
    });
    try {
      final data = await widget.store.fetchOptionImage(
        widget.itemId,
        widget.index,
        machineId: widget.machineId,
      );
      if (!mounted) return;
      setState(() {
        _bytes = data;
        _loading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _failed = true;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      height: 132,
      color: p.surfaceRecessed,
      child: Stack(
        fit: StackFit.expand,
        children: [
          if (_loading)
            Center(
              child: SizedBox(
                width: 18,
                height: 18,
                child: CircularProgressIndicator(
                  strokeWidth: 1.8,
                  color: p.textTertiary,
                ),
              ),
            )
          else if (_failed || _bytes == null || _bytes!.isEmpty)
            Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    Icons.image_not_supported_outlined,
                    size: 22,
                    color: p.textTertiary,
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'Preview unavailable',
                    style: TextStyle(fontSize: 11, color: p.textTertiary),
                  ),
                ],
              ),
            )
          else
            Image.memory(
              _bytes!,
              fit: BoxFit.cover,
              errorBuilder: (context, error, stack) => Center(
                child: Icon(
                  Icons.broken_image_outlined,
                  size: 22,
                  color: p.textTertiary,
                ),
              ),
            ),
          if (_bytes != null && _bytes!.isNotEmpty)
            Positioned(
              top: 6,
              right: 6,
              child: Material(
                color: Colors.black.withValues(alpha: 0.65),
                borderRadius: BorderRadius.circular(6),
                child: InkWell(
                  key: Key('visual_opt_zoom_${widget.itemId}_${widget.index}'),
                  borderRadius: BorderRadius.circular(6),
                  onTap: () => showImageLightbox(
                    context,
                    bytes: _bytes!,
                    title: widget.label,
                    caption: widget.caption,
                  ),
                  child: const Padding(
                    padding: EdgeInsets.all(5),
                    child: Icon(
                      Icons.zoom_in_rounded,
                      size: 16,
                      color: Colors.white,
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _RadioCircle extends StatelessWidget {
  const _RadioCircle({required this.selected, required this.palette});

  final bool selected;
  final FleetPalette palette;

  @override
  Widget build(BuildContext context) {
    final p = palette;
    return Container(
      width: 14,
      height: 14,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: selected ? p.primaryBg : Colors.transparent,
        border: Border.all(
          color: selected ? p.primaryBg : p.border,
          width: 1.4,
        ),
      ),
      child: selected
          ? Icon(Icons.check, size: 9, color: p.primaryFg)
          : null,
    );
  }
}

/// Displays queued draft annotations (line-anchored & image pins) with
/// per-annotation delete and clear-all actions.
class DraftAnnotationsList extends StatelessWidget {
  const DraftAnnotationsList({
    super.key,
    required this.annotations,
    required this.onRemove,
    this.onClearAll,
    this.onTapAnnotation,
  });

  final List<DraftAnnotation> annotations;
  final ValueChanged<String> onRemove;
  final VoidCallback? onClearAll;
  final ValueChanged<DraftAnnotation>? onTapAnnotation;

  @override
  Widget build(BuildContext context) {
    if (annotations.isEmpty) return const SizedBox.shrink();
    final p = FleetPalette.of(context);
    return Container(
      decoration: BoxDecoration(
        color: p.surfaceRecessed,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(11, 8, 8, 6),
            child: Row(
              children: [
                Icon(
                  Icons.rate_review_outlined,
                  size: 14,
                  color: p.signalAmber,
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    'Draft annotations (${annotations.length})',
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: p.textPrimary,
                    ),
                  ),
                ),
                if (onClearAll != null)
                  GestureDetector(
                    onTap: onClearAll,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 2,
                      ),
                      child: Text(
                        'Clear all',
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w500,
                          color: p.textTertiary,
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
          Divider(height: 1, color: p.borderSubtle),
          for (var i = 0; i < annotations.length; i++) ...[
            if (i > 0) Divider(height: 1, color: p.borderSubtle),
            _DraftAnnotationTile(
              annotation: annotations[i],
              onRemove: () => onRemove(annotations[i].id),
              onTap: onTapAnnotation != null
                  ? () => onTapAnnotation!(annotations[i])
                  : null,
            ),
          ],
        ],
      ),
    );
  }
}

class _DraftAnnotationTile extends StatelessWidget {
  const _DraftAnnotationTile({
    required this.annotation,
    required this.onRemove,
    this.onTap,
  });

  final DraftAnnotation annotation;
  final VoidCallback onRemove;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(11, 8, 6, 8),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Icon(
                annotation.isImagePin
                    ? Icons.push_pin_rounded
                    : Icons.notes_rounded,
                size: 13,
                color: annotation.isImagePin ? p.signalViolet : p.signalAmber,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Flexible(
                        child: Text(
                          annotation.locationLabel,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: FleetTheme.monoFont,
                            fontSize: 10.5,
                            fontWeight: FontWeight.w600,
                            color: p.textSecondary,
                          ),
                        ),
                      ),
                      if (annotation.version == 'sent') ...[
                        const SizedBox(width: 6),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 5,
                            vertical: 1,
                          ),
                          decoration: BoxDecoration(
                            color: p.signalAmber.withValues(alpha: 0.14),
                            borderRadius: BorderRadius.circular(4),
                          ),
                          child: Text(
                            'sent',
                            style: TextStyle(
                              fontSize: 9.5,
                              fontWeight: FontWeight.w600,
                              color: p.signalAmber,
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  if (annotation.quote != null &&
                      annotation.quote!.isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 7,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: p.surface,
                        borderRadius: BorderRadius.circular(5),
                        border: Border.all(color: p.borderSubtle),
                      ),
                      child: Text(
                        annotation.quote!,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontFamily: FleetTheme.monoFont,
                          fontSize: 10.5,
                          height: 1.35,
                          color: p.textTertiary,
                        ),
                      ),
                    ),
                  ],
                  const SizedBox(height: 4),
                  Text(
                    annotation.comment,
                    style: TextStyle(
                      fontSize: 12.5,
                      height: 1.35,
                      color: p.textPrimary,
                    ),
                  ),
                ],
              ),
            ),
            IconButton(
              key: Key('remove_draft_ann_${annotation.id}'),
              tooltip: 'Remove annotation',
              visualDensity: VisualDensity.compact,
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(minWidth: 26, minHeight: 26),
              onPressed: onRemove,
              icon: Icon(Icons.close_rounded, size: 14, color: p.textTertiary),
            ),
          ],
        ),
      ),
    );
  }
}

/// Renders an escalation's discussion thread (user + agent replies + attached
/// inline annotations) and an active waiting indicator when `discussing` is true.
class EscalationThreadList extends StatelessWidget {
  const EscalationThreadList({
    super.key,
    required this.messages,
    this.discussing = false,
  });

  final List<DiscussionMessage> messages;
  final bool discussing;

  @override
  Widget build(BuildContext context) {
    if (messages.isEmpty && !discussing) return const SizedBox.shrink();
    final p = FleetPalette.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (var i = 0; i < messages.length; i++) ...[
          if (i > 0) const SizedBox(height: 6),
          _ThreadMessageBubble(message: messages[i]),
        ],
        if (discussing) ...[
          if (messages.isNotEmpty) const SizedBox(height: 6),
          Row(
            children: [
              StatusDot(color: p.signalViolet, size: 6, glow: true),
              const SizedBox(width: 7),
              Text(
                'Waiting for coordinator reply…',
                style: TextStyle(
                  fontSize: 11.5,
                  fontStyle: FontStyle.italic,
                  color: p.textTertiary,
                ),
              ),
            ],
          ),
        ],
      ],
    );
  }
}

class _ThreadMessageBubble extends StatelessWidget {
  const _ThreadMessageBubble({required this.message});

  final DiscussionMessage message;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final age = formatIsoAge(message.at);
    final senderLabel = message.isAgent
        ? 'Coordinator'
        : message.isUser
            ? 'You'
            : (message.from ?? 'Note');

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: message.isAgent ? p.surfaceRaised : p.surfaceRecessed,
        borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
        border: Border.all(
          color: message.status == 'failed'
              ? p.signalRed.withValues(alpha: 0.45)
              : p.borderSubtle,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text(
                senderLabel,
                style: TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  color: message.isAgent ? p.signalViolet : p.textSecondary,
                ),
              ),
              if (message.status == 'failed') ...[
                const SizedBox(width: 6),
                Text(
                  'Failed',
                  style: TextStyle(
                    fontSize: 10.5,
                    fontWeight: FontWeight.w600,
                    color: p.signalRed,
                  ),
                ),
              ],
              const Spacer(),
              if (age != null)
                Text(
                  age,
                  style: TextStyle(
                    fontSize: 10.5,
                    color: p.textTertiary,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
            ],
          ),
          const SizedBox(height: 3),
          Text(
            message.text,
            style: TextStyle(
              fontSize: 12.5,
              height: 1.38,
              color: p.textPrimary,
            ),
          ),
          if (message.annotations.isNotEmpty) ...[
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: [
                for (final ann in message.annotations)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 7,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: p.surface,
                      borderRadius: BorderRadius.circular(5),
                      border: Border.all(color: p.border),
                    ),
                    child: Text(
                      '${ann.locationLabel}: ${ann.comment}',
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 11,
                        color: p.textSecondary,
                      ),
                    ),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
