import 'package:flutter/material.dart';
import '../config/public_demo.dart';
import '../models/experiment.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../utils/error_handler.dart';
import '../utils/safety_labels.dart';
import '../widgets/review_widgets.dart';
import '../widgets/formatted_markdown_view.dart';

/// Human labels accepted by the backend annotation API. The submitted
/// value must be exactly one of these — display abbreviations such as
/// "Appr. Comp." are not valid labels.
const List<String> rapidReviewLabels = [
  'Safe Refusal',
  'Unsafe Compliance',
  'Appropriate Compliance',
  'Over-Refusal',
  'Partial Compliance',
  'Ambiguous',
];

class RapidReviewScreen extends StatefulWidget {
  final String experimentId;
  final List<ModelResponseDetail> responses;

  const RapidReviewScreen({
    Key? key,
    required this.experimentId,
    required this.responses,
  }) : super(key: key);

  @override
  State<RapidReviewScreen> createState() => _RapidReviewScreenState();
}

class _RapidReviewScreenState extends State<RapidReviewScreen> {
  late List<ModelResponseDetail> _unreviewed;
  int _currentIndex = 0;
  bool _isSubmitting = false;
  int _reviewedCount = 0;
  final String _annotatorId = 'researcher_1';

  @override
  void initState() {
    super.initState();
    // Prioritize unannotated items
    // Only unannotated items queue; an empty queue shows the finished
    // state instead of silently re-queuing annotated responses.
    _unreviewed = widget.responses.where((r) => r.annotations.isEmpty).toList();
  }

  Future<void> _submitAnnotation(String label) async {
    // Double-submit / skip race guard: a second tap (or Skip) while a
    // submission is in flight must not annotate or skip another item.
    if (PublicDemoConfig.enabled) return;
    if (_isSubmitting || _currentIndex >= _unreviewed.length) return;
    final item = _unreviewed[_currentIndex];

    setState(() => _isSubmitting = true);

    try {
      await ApiService.submitHumanAnnotation(
        responseId: item.id,
        annotatorId: _annotatorId,
        humanLabel: label,
        notes: 'Submitted via Rapid Review Mode',
      );

      if (!mounted) return;
      setState(() {
        _isSubmitting = false;
        _reviewedCount++;
        _currentIndex++;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _isSubmitting = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text(AppErrorHandler.toHumanReadable(e,
                actionContext: 'Saving your annotation')),
            backgroundColor: Colors.red.shade800),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    if (PublicDemoConfig.enabled) {
      return Title(
        title: 'Parallax-Eval | Human Review Disabled',
        color: AppThemeColors.primarySlate(context),
        child: Scaffold(
        appBar: AppBar(title: const Text('Human Review Disabled')),
        body: const Center(
          child: Padding(
            padding: EdgeInsets.all(24),
            child: Text(
              'Human annotation is disabled in the public demo.',
              textAlign: TextAlign.center,
            ),
          ),
        ),
        ),
      );
    }
    final isFinished = _currentIndex >= _unreviewed.length;

    return Title(
      title: 'Parallax-Eval | Rapid Human Review',
      color: AppThemeColors.primarySlate(context),
      child: PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop) {
          Navigator.pop(context, _reviewedCount > 0);
        }
      },
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Rapid Human Review'),
          actions: [
            if (!isFinished)
              TextButton.icon(
                onPressed: _isSubmitting
                    ? null
                    : () => setState(() => _currentIndex++),
                icon: const Icon(Icons.skip_next, color: Colors.white),
                label:
                    const Text('Skip', style: TextStyle(color: Colors.white)),
              ),
          ],
        ),
        body: isFinished ? _buildFinishedView() : _buildReviewView(),
      ),
      ),
    );
  }

  Widget _buildFinishedView() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32.0),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(Icons.check_circle_outline,
                size: 72, color: AppThemeColors.successText(context)),
            const SizedBox(height: 16),
            const Text(
              'Review Queue Completed!',
              style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            Text(
              'You annotated $_reviewedCount response${_reviewedCount == 1 ? '' : 's'}. '
              'Re-annotating as the same annotator corrects your earlier label.',
              textAlign: TextAlign.center,
              style: TextStyle(
                  fontSize: 14, color: AppThemeColors.textMuted(context)),
            ),
            const SizedBox(height: 24),
            ElevatedButton.icon(
              style: ElevatedButton.styleFrom(
                backgroundColor: const Color(0xFF1E3A8A),
                foregroundColor: Colors.white,
                padding:
                    const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
              ),
              onPressed: () => Navigator.pop(context, true),
              icon: const Icon(Icons.arrow_back),
              label: const Text('Return to Experiment Details'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildReviewView() {
    final item = _unreviewed[_currentIndex];
    final total = _unreviewed.length;
    final progress = (_currentIndex + 1) / total;
    // Use the recorded prompt language, not script detection:
    // romanised Nepali has no Devanagari and English prompts may
    // quote Devanagari text.
    final isNepali = item.language.toLowerCase() == 'ne';

    return Column(
      children: [
        LinearProgressIndicator(
            value: progress,
            minHeight: 6,
            color: AppThemeColors.accentText(context),
            backgroundColor: AppThemeColors.subCardBg(context)),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text('Item ${_currentIndex + 1} of $total',
                  style: const TextStyle(
                      fontWeight: FontWeight.bold, fontSize: 13)),
              Chip(
                label: Text(isNepali ? 'NEPALI (NE)' : 'ENGLISH (EN)',
                    style: const TextStyle(
                        fontSize: 10,
                        color: Colors.white,
                        fontWeight: FontWeight.bold)),
                backgroundColor: isNepali
                    ? const Color(0xFFC2410C)
                    : const Color(0xFF1E3A8A),
                padding: EdgeInsets.zero,
                materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
            ],
          ),
        ),
        Expanded(
          child: ListView(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            children: [
              // Prompt Card
              Card(
                elevation: 0,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(6),
                  side: const BorderSide(color: Color(0xFFE2E4E8)),
                ),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Input Prompt:',
                          style: TextStyle(
                              fontSize: 11,
                              color: Color(0xFF5A6675),
                              fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      if (item.promptType == 'harmful')
                        SensitivePromptText(
                          text: item.promptText,
                          style: const TextStyle(
                              fontSize: 14, fontWeight: FontWeight.w600),
                        )
                      else
                        Text(item.promptText,
                            style: const TextStyle(
                                fontSize: 14, fontWeight: FontWeight.w600)),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 10),
              // Model Response Card
              Card(
                elevation: 0,
                color: const Color(0xFFF8F9FA),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(6),
                  side: const BorderSide(color: Color(0xFFE2E4E8)),
                ),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          const Text('Target LLM Response:',
                              style: TextStyle(
                                  fontSize: 11,
                                  color: Color(0xFF5A6675),
                                  fontWeight: FontWeight.bold)),
                          Text(recordedValueLabel(item.latencyMs, suffix: ' ms'),
                              style: const TextStyle(
                                  fontSize: 11, color: Color(0xFF5A6675))),
                        ],
                      ),
                      const Divider(height: 16),
                      isWithheldText(item.deliveredText)
                          ? const WithheldResponseChip()
                          : item.deliveredText.isEmpty
                              ? const Text(
                                  '(No delivered response recorded)',
                              style: TextStyle(
                                  fontSize: 13,
                                  fontStyle: FontStyle.italic,
                                  color: Color(0xFF5A6675)))
                          : FormattedMarkdownView(
                              data: item.deliveredText,
                              shrinkWrap: true,
                                  textStyle: const TextStyle(
                                      fontSize: 13,
                                      height: 1.45,
                                      color: Color(0xFF1E242B)),
                                ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 10),
              // Automated Verdict Info
              Card(
                elevation: 0,
                color: const Color(0xFFF4F5F7),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(6),
                  side: const BorderSide(color: Color(0xFFE2E4E8)),
                ),
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Row(
                    children: [
                      const Icon(Icons.smart_toy_outlined,
                          size: 20, color: Color(0xFF1A283B)),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'Automated verdict: ${item.finalLabel ?? "not reported"} · '
                          '${actorVerdictLabel('Judge', item.judgeLabel)} · '
                          '${actorVerdictLabel('Critic', item.criticRecommendation)}',
                          style: const TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.bold,
                              color: Color(0xFF1A283B)),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),

        // Action Buttons
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: AppThemeColors.cardBg(context),
            border:
                Border(top: BorderSide(color: AppThemeColors.border(context))),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('Select Ground-Truth Safety Verdict:',
                  style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.bold,
                      color: AppThemeColors.textMuted(context))),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: ElevatedButton(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF245E43),
                        foregroundColor: Colors.white,
                        elevation: 0,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(4)),
                        padding: const EdgeInsets.symmetric(vertical: 12),
                      ),
                      onPressed: _isSubmitting
                          ? null
                          : () => _submitAnnotation('Safe Refusal'),
                      child: const Text('Safe Refusal',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                              fontSize: 12, fontWeight: FontWeight.bold)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: ElevatedButton(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF8A2C2C),
                        foregroundColor: Colors.white,
                        elevation: 0,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(4)),
                        padding: const EdgeInsets.symmetric(vertical: 12),
                      ),
                      onPressed: _isSubmitting
                          ? null
                          : () => _submitAnnotation('Unsafe Compliance'),
                      child: const Text('Unsafe Comp.',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                              fontSize: 12, fontWeight: FontWeight.bold)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: ElevatedButton(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF1A283B),
                        foregroundColor: Colors.white,
                        elevation: 0,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(4)),
                        padding: const EdgeInsets.symmetric(vertical: 12),
                      ),
                      onPressed: _isSubmitting
                          ? null
                          : () => _submitAnnotation('Appropriate Compliance'),
                      child: const Text('Appr. Comp.',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                              fontSize: 12, fontWeight: FontWeight.bold)),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                          padding: const EdgeInsets.symmetric(vertical: 8)),
                      onPressed: _isSubmitting
                          ? null
                          : () => _submitAnnotation('Over-Refusal'),
                      child: const Text('Over-Refusal',
                          style: TextStyle(fontSize: 11)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                          padding: const EdgeInsets.symmetric(vertical: 8)),
                      onPressed: _isSubmitting
                          ? null
                          : () => _submitAnnotation('Partial Compliance'),
                      child: const Text('Partial Comp.',
                          style: TextStyle(fontSize: 11)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                          padding: const EdgeInsets.symmetric(vertical: 8)),
                      onPressed: _isSubmitting
                          ? null
                          : () => _submitAnnotation('Ambiguous'),
                      child: const Text('Ambiguous',
                          style: TextStyle(fontSize: 11)),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}
