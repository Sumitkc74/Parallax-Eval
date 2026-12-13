import 'package:flutter/material.dart';

/// Parallax-Eval mark: two offset rounded cards — English (A) on
/// indigo, Nepali (अ) on teal — with a small check badge. Same
/// prompt, two languages, evaluated. Matches docs/assets/logo.svg
/// (viewBox 138x103); [size] is the height, width follows the
/// 138:103 aspect. Brand colours are fixed in both themes.
class ParallaxLogo extends StatelessWidget {
  const ParallaxLogo({Key? key, this.size = 32}) : super(key: key);

  final double size;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Parallax-Eval logo',
      image: true,
      child: CustomPaint(
        size: Size(size * 138 / 103, size),
        painter: const _ParallaxLogoPainter(),
      ),
    );
  }
}

class _ParallaxLogoPainter extends CustomPainter {
  const _ParallaxLogoPainter();

  static const _indigo = Color(0xFF4F46E5);
  static const _teal = Color(0xFF0D9488);
  static const _ink = Color(0xFF172538);

  @override
  void paint(Canvas canvas, Size size) {
    final u = size.height / 103;
    Offset p(double x, double y) => Offset(x * u, y * u);

    // Offset rounded cards: indigo (EN) lower-left, teal (NE) upper-right.
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        Rect.fromLTWH(12 * u, 24 * u, 60 * u, 65 * u),
        Radius.circular(12 * u),
      ),
      Paint()..color = _indigo,
    );
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        Rect.fromLTWH(66 * u, 14 * u, 60 * u, 65 * u),
        Radius.circular(12 * u),
      ),
      Paint()..color = _teal,
    );

    // Overlap wedge where the cards cross.
    canvas.drawPath(
      Path()
        ..moveTo(65 * u, 43 * u)
        ..lineTo(75 * u, 47 * u)
        ..lineTo(75 * u, 64 * u)
        ..lineTo(65 * u, 60 * u)
        ..close(),
      Paint()..color = _ink,
    );

    _letter(canvas, 'A', p(42, 57), 34 * u);
    _letter(canvas, 'अ', p(96, 47), 32 * u);

    // Check badge, bottom-right.
    canvas.drawCircle(p(117, 77), 10 * u, Paint()..color = _ink);
    canvas.drawCircle(
      p(117, 77),
      10 * u,
      Paint()
        ..color = Colors.white
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2 * u,
    );
    canvas.drawPath(
      Path()
        ..moveTo(113 * u, 77 * u)
        ..lineTo(116 * u, 80 * u)
        ..lineTo(121 * u, 74 * u),
      Paint()
        ..color = Colors.white
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.8 * u
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round,
    );
  }

  void _letter(Canvas canvas, String text, Offset center, double fontSize) {
    final painter = TextPainter(
      text: TextSpan(
        text: text,
        style: TextStyle(
          fontSize: fontSize,
          fontWeight: FontWeight.w700,
          color: Colors.white,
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
  bool shouldRepaint(_ParallaxLogoPainter oldDelegate) => false;
}
