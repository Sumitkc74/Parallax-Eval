import 'package:flutter/material.dart';
import '../theme/app_theme.dart';

/// Parallax-Eval mark: one shield split in two — English (A) on the
/// paper half, Nepali (अ) on the teal half. Safety evaluation across
/// both languages in a single shape. Brand colours are fixed; only
/// the outline follows the theme so the paper half stays visible on
/// light backgrounds. Source artwork: docs/assets/logo.svg.
class ParallaxLogo extends StatelessWidget {
  const ParallaxLogo({Key? key, this.size = 32}) : super(key: key);

  final double size;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Parallax-Eval logo',
      image: true,
      child: CustomPaint(
        size: Size.square(size),
        painter: _ParallaxLogoPainter(
          outline: AppThemeColors.textPrimary(context),
        ),
      ),
    );
  }
}

class _ParallaxLogoPainter extends CustomPainter {
  const _ParallaxLogoPainter({required this.outline});

  final Color outline;

  static const _paper = Color(0xFFF2EFE9);
  static const _teal = Color(0xFF14B39A);
  static const _navy = Color(0xFF16283F);

  @override
  void paint(Canvas canvas, Size size) {
    final u = size.width / 100;
    Offset p(double x, double y) => Offset(x * u, y * u);

    // Left half (paper) and right half (teal) of one shield.
    final left = Path()
      ..moveTo(50 * u, 10 * u)
      ..lineTo(18 * u, 21 * u)
      ..lineTo(18 * u, 50 * u)
      ..lineTo(50 * u, 90 * u)
      ..close();
    final right = Path()
      ..moveTo(50 * u, 10 * u)
      ..lineTo(82 * u, 21 * u)
      ..lineTo(82 * u, 50 * u)
      ..lineTo(50 * u, 90 * u)
      ..close();
    canvas.drawPath(left, Paint()..color = _paper);
    canvas.drawPath(right, Paint()..color = _teal);
    canvas.drawPath(
      Path()
        ..moveTo(50 * u, 10 * u)
        ..lineTo(82 * u, 21 * u)
        ..lineTo(82 * u, 50 * u)
        ..lineTo(50 * u, 90 * u)
        ..lineTo(18 * u, 50 * u)
        ..lineTo(18 * u, 21 * u)
        ..close(),
      Paint()
        ..color = outline
        ..style = PaintingStyle.stroke
        ..strokeWidth = 3 * u
        ..strokeJoin = StrokeJoin.round,
    );

    _letter(canvas, 'A', p(34, 44), 27 * u, _navy);
    _letter(canvas, 'अ', p(66, 44), 25 * u, Colors.white);
  }

  void _letter(
    Canvas canvas,
    String text,
    Offset center,
    double fontSize,
    Color color,
  ) {
    final painter = TextPainter(
      text: TextSpan(
        text: text,
        style: TextStyle(
          fontSize: fontSize,
          fontWeight: FontWeight.w700,
          color: color,
          height: 1,
        ),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    painter.paint(
      canvas,
      center - Offset(painter.width / 2, painter.height / 2),
    );
  }

  @override
  bool shouldRepaint(_ParallaxLogoPainter oldDelegate) =>
      outline != oldDelegate.outline;
}
