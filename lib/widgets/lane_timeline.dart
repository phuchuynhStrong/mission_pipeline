import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../models/fleet_models.dart';
import '../theme/fleet_theme.dart';

/// Monochrome-framed Linear-style mission lane timeline CustomPainter.
class LaneTimelineWidget extends StatelessWidget {
  const LaneTimelineWidget({
    super.key,
    required this.timeline,
  });

  final TimelineLayout timeline;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    if (timeline.isEmpty) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 16),
        child: Text(
          'No agent lane activity recorded yet.',
          style: TextStyle(fontSize: 13, color: p.textTertiary),
        ),
      );
    }

    const double tickAxisWidth = 48;
    const double slotWidth = 44;
    const double colPadding = 16;
    const double headerHeight = 28;
    final double totalSlotsWidth = timeline.columns.fold<double>(
      0,
      (sum, c) => sum + math.max(72, c.slots * slotWidth + colPadding),
    );
    final double canvasWidth = math.max(320, tickAxisWidth + totalSlotsWidth + 16);
    final double canvasHeight = math.max(128, timeline.height + headerHeight + 12);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: SizedBox(
            width: canvasWidth,
            height: canvasHeight,
            child: CustomPaint(
              painter: LaneTimelinePainter(
                timeline: timeline,
                palette: p,
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class LaneTimelinePainter extends CustomPainter {
  LaneTimelinePainter({
    required this.timeline,
    required this.palette,
  });

  final TimelineLayout timeline;
  final FleetPalette palette;

  static const double _tickAxisWidth = 48;
  static const double _slotWidth = 44;
  static const double _colPadding = 16;
  static const double _headerHeight = 28;

  static Color roleColor(String role, FleetPalette p) {
    switch (role) {
      case 'reader':
        return const Color(0xFF38BDF8);
      case 'validator':
      case 'senior':
      case 'planner':
        return p.signalViolet;
      case 'build':
        return const Color(0xFF60A5FA);
      case 'review':
      case 'greptile':
        return p.signalAmber;
      case 'verify':
      case 'autogate':
        return p.signalGreen;
      default:
        return p.textSecondary;
    }
  }

  @override
  void paint(Canvas canvas, Size size) {
    final gridPaint = Paint()
      ..color = palette.borderSubtle
      ..strokeWidth = 1;

    final colRects = <String, ({double x, double width, int slots})>{};
    double cursorX = _tickAxisWidth;
    for (final col in timeline.columns) {
      final w = math.max(72.0, col.slots * _slotWidth + _colPadding);
      colRects[col.role] = (x: cursorX, width: w, slots: col.slots);

      final tp = TextPainter(
        text: TextSpan(
          text: col.role,
          style: TextStyle(
            color: palette.textSecondary,
            fontSize: 11,
            fontWeight: FontWeight.w500,
          ),
        ),
        textDirection: TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: w - 6);
      tp.paint(
        canvas,
        Offset(cursorX + (w - tp.width) / 2, (_headerHeight - tp.height) / 2),
      );

      canvas.drawLine(
        Offset(cursorX, _headerHeight),
        Offset(cursorX, size.height),
        gridPaint,
      );
      cursorX += w;
    }

    canvas.drawLine(
      Offset(0, _headerHeight),
      Offset(size.width, _headerHeight),
      gridPaint,
    );

    for (final band in timeline.bands) {
      final top = _headerHeight + band.y1;
      final bottom = _headerHeight + band.y2;
      final bandColor = switch (band.kind) {
        'wait' => palette.signalAmber.withValues(alpha: 0.10),
        'skip' => palette.signalViolet.withValues(alpha: 0.08),
        _ => palette.surfaceRecessed,
      };
      canvas.drawRect(
        Rect.fromLTRB(_tickAxisWidth, top, size.width, bottom),
        Paint()..color = bandColor,
      );
      final tp = TextPainter(
        text: TextSpan(
          text: band.label,
          style: TextStyle(
            color: band.kind == 'wait'
                ? palette.signalAmber
                : palette.textTertiary,
            fontSize: 10.5,
            fontWeight: FontWeight.w500,
          ),
        ),
        textDirection: TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: size.width - _tickAxisWidth - 14);
      tp.paint(
        canvas,
        Offset(_tickAxisWidth + 10, top + ((bottom - top) - tp.height) / 2),
      );
    }

    for (final tick in timeline.ticks) {
      final y = _headerHeight + tick.y;
      canvas.drawLine(
        Offset(_tickAxisWidth, y),
        Offset(size.width, y),
        Paint()
          ..color = palette.borderSubtle.withValues(alpha: 0.65)
          ..strokeWidth = 0.75,
      );
      final tp = TextPainter(
        text: TextSpan(
          text: tick.label,
          style: TextStyle(
            color: palette.textTertiary,
            fontSize: 10,
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(_tickAxisWidth - tp.width - 8, y - tp.height / 2));
    }

    for (final bar in timeline.bars) {
      final col = colRects[bar.role];
      if (col == null) continue;
      final slotSpan = (col.width - _colPadding) / math.max(1, col.slots);
      final barWidth = math.max(28.0, slotSpan - 8);
      final left =
          col.x + _colPadding / 2 + bar.slot * slotSpan + (slotSpan - barWidth) / 2;
      final top = _headerHeight + bar.y1;
      final bottom = _headerHeight + math.max(bar.y2, bar.y1 + 10);
      final height = bottom - top;
      final rrect = RRect.fromRectAndRadius(
        Rect.fromLTRB(left, top, left + barWidth, bottom),
        const Radius.circular(5),
      );

      final isFailed = bar.outcome == 'failed' || bar.outcome == 'error';
      final baseColor = isFailed ? palette.signalRed : roleColor(bar.role, palette);

      canvas.drawRRect(
        rrect,
        Paint()..color = baseColor.withValues(alpha: bar.open ? 0.22 : 0.85),
      );
      if (bar.open) {
        canvas.drawRRect(
          rrect,
          Paint()
            ..color = baseColor
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.4,
        );
      }

      if (height >= 24 && bar.duration.isNotEmpty) {
        final tp = TextPainter(
          text: TextSpan(
            text: bar.duration,
            style: TextStyle(
              color: bar.open ? baseColor : const Color(0xFF09090B),
              fontSize: 10,
              fontWeight: FontWeight.w600,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
          textDirection: TextDirection.ltr,
          maxLines: 1,
        )..layout(maxWidth: barWidth - 4);
        if (tp.width <= barWidth - 2) {
          tp.paint(
            canvas,
            Offset(left + (barWidth - tp.width) / 2, top + (height - tp.height) / 2),
          );
        }
      }
    }
  }

  @override
  bool shouldRepaint(covariant LaneTimelinePainter oldDelegate) {
    return oldDelegate.timeline != timeline || oldDelegate.palette != palette;
  }
}
