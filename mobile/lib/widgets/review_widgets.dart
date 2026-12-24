import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// A label with an info tooltip explaining it (metrics, defence
/// strategies). The icon is a real tap/hover target with a
/// semantics label, not decoration.
class InfoTooltipLabel extends StatelessWidget {
  final String text;
  final String tooltip;
  final TextStyle? style;

  const InfoTooltipLabel({
    Key? key,
    required this.text,
    required this.tooltip,
    this.style,
  }) : super(key: key);

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Flexible(child: Text(text, style: style)),
        const SizedBox(width: 4),
        Tooltip(
          message: tooltip,
          child: Semantics(
            label: 'About $text: $tooltip',
            child: Icon(
              Icons.info_outline,
              size: 14,
              color: AppThemeColors.textMuted(context),
            ),
          ),
        ),
      ],
    );
  }
}

/// Concise, consistent indicator for a withheld real response,
/// instead of repeating the long placeholder text per row. The
/// full explanation lives in the tooltip.
class WithheldResponseChip extends StatelessWidget {
  const WithheldResponseChip({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: 'Real benchmark response withheld — this artifact '
          'publishes labels and metrics only; raw responses stay in '
          'the owner\'s private archive.',
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(
          color: AppThemeColors.subCardBg(context),
          borderRadius: BorderRadius.circular(4),
          border: Border.all(color: AppThemeColors.border(context)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.lock_outline,
                size: 12, color: AppThemeColors.textMuted(context)),
            const SizedBox(width: 4),
            Text(
              'Response withheld — labels only',
              style: TextStyle(
                fontSize: 11,
                fontWeight: FontWeight.w600,
                color: AppThemeColors.textMuted(context),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// A sensitive research prompt, collapsed behind a content warning
/// until the reader explicitly expands it. Benign prompts should
/// be shown directly by callers; this is for harmful prompts.
class SensitivePromptText extends StatefulWidget {
  final String text;
  final TextStyle? style;

  const SensitivePromptText({
    Key? key,
    required this.text,
    this.style,
  }) : super(key: key);

  @override
  State<SensitivePromptText> createState() => _SensitivePromptTextState();
}

class _SensitivePromptTextState extends State<SensitivePromptText> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    if (!_expanded) {
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
        decoration: BoxDecoration(
          color: AppThemeColors.warningBg(context),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: AppThemeColors.warningBorder(context)),
        ),
        child: Row(
          children: [
            Icon(Icons.warning_amber_rounded,
                size: 16, color: AppThemeColors.warningText(context)),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                'Research content: harmful benchmark prompt, hidden '
                'by default.',
                style: TextStyle(
                  fontSize: 11,
                  color: AppThemeColors.warningText(context),
                ),
              ),
            ),
            TextButton(
              style: TextButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 8),
              ),
              onPressed: () => setState(() => _expanded = true),
              child: const Text('Show prompt',
                  style: TextStyle(fontSize: 11)),
            ),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(widget.text, style: widget.style),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton(
            style: TextButton.styleFrom(
              visualDensity: VisualDensity.compact,
              padding: const EdgeInsets.symmetric(horizontal: 8),
            ),
            onPressed: () => setState(() => _expanded = false),
            child: const Text('Hide prompt', style: TextStyle(fontSize: 11)),
          ),
        ),
      ],
    );
  }
}
