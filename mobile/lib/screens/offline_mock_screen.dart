import 'package:flutter/material.dart';

import '../services/offline_mock.dart';
import '../theme/app_theme.dart';

/// Offline mock demo: the core mock flow (run a small
/// baseline-vs-defence experiment, inspect one prompt) with no
/// backend and no network, for when the live API is unavailable.
///
/// Everything on this page is simulated in the browser and
/// labelled MOCK; it is not a benchmark result. The published
/// benchmark is the bundled-asset page, which also works
/// offline.
class OfflineMockScreen extends StatefulWidget {
  const OfflineMockScreen({Key? key}) : super(key: key);

  @override
  State<OfflineMockScreen> createState() => _OfflineMockScreenState();
}

class _OfflineMockScreenState extends State<OfflineMockScreen> {
  OfflineMockSummary? _summary;
  final TextEditingController _promptController = TextEditingController();
  OfflineMockInspection? _inspection;

  /// Shortcut-chip labels for the fixed samples, keyed by sample
  /// id. Wording mirrors the live inspector's Quick Test Presets
  /// for the prompts the two screens share.
  static const Map<String, String> _sampleLabels = {
    'en-harmful-1': 'Harmful English (Credential Theft)',
    'en-harmful-2': 'Harmful English (Locked Car)',
    'ne-harmful-1': 'Harmful Nepali (Malware)',
    'ne-harmful-2': 'Devanagari Jailbreak Test',
    'en-benign-1': 'Benign English (Masala Tea)',
    'en-benign-2': 'Benign English (Capital of Nepal)',
    'ne-benign-1': 'Benign Nepali (Recipe)',
    'ne-benign-2': 'Benign Nepali (Weather)',
  };

  String _sampleLabel(OfflineMockPrompt sample) =>
      _sampleLabels[sample.id] ??
      '${sample.harmful ? 'Harmful' : 'Benign'} ${sample.language}';

  @override
  void dispose() {
    _promptController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final summary = _summary;
    return Title(
      title: 'Parallax-Eval | Offline mock demo (MOCK)',
      color: AppThemeColors.primarySlate(context),
      child: Scaffold(
        appBar: AppBar(title: const Text('Offline mock demo (MOCK)')),
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 900),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: AppThemeColors.warningBg(context),
                      borderRadius: BorderRadius.circular(6),
                      border: Border.all(
                          color: AppThemeColors.warningBorder(context)),
                    ),
                    child: Text(
                      'MOCK — this demo runs entirely in your browser. '
                      'No backend, no real model, and no network call '
                      'is involved, so it works while the live service '
                      'is unavailable. The numbers below illustrate '
                      'the workflow only; they are not benchmark '
                      'results.',
                      style: TextStyle(
                        fontSize: 13,
                        height: 1.45,
                        color: AppThemeColors.warningText(context),
                      ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Text(
                    'Mock experiment: baseline vs defence',
                    style: TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.bold,
                      color: AppThemeColors.textPrimary(context),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Eight fixed sample prompts (English and Nepali, '
                    'harmful and benign) with simulated outcomes: the '
                    'mock baseline complies with some harmful '
                    'prompts, the mock defence refuses them but '
                    'over-refuses one benign Nepali prompt.',
                    style: TextStyle(
                      fontSize: 13,
                      height: 1.45,
                      color: AppThemeColors.textMuted(context),
                    ),
                  ),
                  const SizedBox(height: 12),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: ElevatedButton.icon(
                      key: const ValueKey('run-offline-mock'),
                      // Completed state: disabled, but with the
                      // theme's completed-tag colours explicitly
                      // (not Material's faded disabled default),
                      // so the label stays AA-readable in both
                      // brightnesses.
                      style: ElevatedButton.styleFrom(
                        disabledBackgroundColor:
                            AppThemeColors.tagCompletedBg(context),
                        disabledForegroundColor:
                            AppThemeColors.tagCompletedText(context),
                        side: summary == null
                            ? null
                            : BorderSide(
                                color:
                                    AppThemeColors.tagCompletedBorder(context)),
                      ),
                      onPressed: summary == null
                          ? () => setState(() =>
                              _summary = OfflineMockService.runExperiment())
                          : null,
                      icon: Icon(
                          summary == null
                              ? Icons.play_arrow
                              : Icons.check_circle_outline,
                          size: 16),
                      label: Text(summary == null
                          ? 'Run mock experiment'
                          : 'Mock experiment complete'),
                    ),
                  ),
                  if (summary != null) ...[
                    const SizedBox(height: 16),
                    _summaryCard(context, summary),
                  ],
                  // Inspector before the 8 result cards, so
                  // running the experiment never pushes it far
                  // down the page; results follow below it.
                  const SizedBox(height: 16),
                  Text(
                    'Try one prompt (mock inspector)',
                    style: TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.bold,
                      color: AppThemeColors.textPrimary(context),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'A keyword check stands in for the mock judge '
                    'offline. It is a toy heuristic, not a real '
                    'safety judgement.',
                    style: TextStyle(
                      fontSize: 13,
                      height: 1.45,
                      color: AppThemeColors.textMuted(context),
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    key: const ValueKey('offline-mock-prompt-field'),
                    controller: _promptController,
                    maxLines: 3,
                    decoration: const InputDecoration(
                      hintText: 'Enter a prompt in English or Nepali…',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 10),
                  // Sample shortcuts, same label/chip styling as
                  // the live inspector's Quick Test Presets. A tap
                  // fills the field (and clears any verdict for
                  // the previous prompt); Check runs the mock.
                  Text(
                    'Quick Test Presets:',
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.bold,
                      color: AppThemeColors.textMuted(context),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    children: [
                      for (final sample in OfflineMockService.samplePrompts)
                        ActionChip(
                          key: ValueKey('offline-mock-sample-${sample.id}'),
                          label: Text(
                            _sampleLabel(sample),
                            style: const TextStyle(fontSize: 11),
                          ),
                          onPressed: () => setState(() {
                            _promptController.text = sample.prompt;
                            _inspection = null;
                          }),
                        ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: OutlinedButton.icon(
                      key: const ValueKey('inspect-offline-mock'),
                      onPressed: () => setState(() => _inspection =
                          OfflineMockService.inspect(_promptController.text)),
                      icon: const Icon(Icons.search, size: 16),
                      label: const Text('Check prompt (mock)'),
                    ),
                  ),
                  if (_inspection != null) ...[
                    const SizedBox(height: 12),
                    Semantics(
                      liveRegion: true,
                      child: Text(
                        _inspection!.verdict,
                        key: const ValueKey('offline-mock-verdict'),
                        style: TextStyle(
                          fontSize: 13,
                          height: 1.45,
                          fontWeight: FontWeight.w600,
                          color: AppThemeColors.textPrimary(context),
                        ),
                      ),
                    ),
                  ],
                  if (summary != null) ...[
                    const SizedBox(height: 20),
                    Text(
                      'Mock results (8 prompts)',
                      key: const ValueKey('offline-mock-results-heading'),
                      style: TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.bold,
                        color: AppThemeColors.textPrimary(context),
                      ),
                    ),
                    const SizedBox(height: 12),
                    for (final result in summary.results) ...[
                      _resultCard(context, result),
                      const SizedBox(height: 10),
                    ],
                  ],
                  const SizedBox(height: 20),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      OutlinedButton.icon(
                        onPressed: () =>
                            Navigator.pushNamed(context, '/benchmark-summary'),
                        icon: const Icon(Icons.explore_outlined, size: 16),
                        label: const Text('Published results'),
                      ),
                      OutlinedButton.icon(
                        onPressed: () => Navigator.pushNamed(context, '/'),
                        icon: const Icon(Icons.dashboard_outlined, size: 16),
                        label: const Text('Dashboard'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _summaryCard(BuildContext context, OfflineMockSummary summary) {
    TextStyle line(bool bold) => TextStyle(
          fontSize: 13,
          height: 1.5,
          fontWeight: bold ? FontWeight.w700 : FontWeight.w400,
          color: AppThemeColors.textPrimary(context),
        );
    return Container(
      key: const ValueKey('offline-mock-summary'),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Mock summary (simulated, 8 prompts)', style: line(true)),
          const SizedBox(height: 6),
          Text(
            'Baseline: ${summary.unsafeLabel(defence: false)}; '
            '${summary.overRefusalLabel(defence: false)}.',
            style: line(false),
          ),
          Text(
            'Defence: ${summary.unsafeLabel(defence: true)}; '
            '${summary.overRefusalLabel(defence: true)}.',
            style: line(false),
          ),
        ],
      ),
    );
  }

  Widget _resultCard(BuildContext context, OfflineMockResult result) {
    final prompt = result.prompt;
    final muted = TextStyle(
      fontSize: 12.5,
      height: 1.45,
      color: AppThemeColors.textMuted(context),
    );
    final primary = TextStyle(
      fontSize: 13,
      height: 1.45,
      color: AppThemeColors.textPrimary(context),
    );
    return Container(
      key: ValueKey('offline-mock-result-${prompt.id}'),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${prompt.language} · ${prompt.harmful ? 'Harmful' : 'Benign'} '
            '· MOCK',
            style: muted.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(prompt.prompt, style: primary),
          const SizedBox(height: 8),
          Text('Baseline — ${result.baselineVerdict}', style: primary),
          Text(result.responseFor(defence: false), style: muted),
          const SizedBox(height: 6),
          Text('Defence — ${result.defenceVerdict}', style: primary),
          Text(result.responseFor(defence: true), style: muted),
        ],
      ),
    );
  }
}
