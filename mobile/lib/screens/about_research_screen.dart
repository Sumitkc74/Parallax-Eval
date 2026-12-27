import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../config/app_version.dart';
import '../theme/app_theme.dart';

/// About the Research: research questions, headline findings,
/// limitations, citation, and links. Numbers stated here are the
/// published v2 results; the live summary page recomputes its
/// table from the recorded runs.
class AboutResearchScreen extends StatelessWidget {
  const AboutResearchScreen({Key? key}) : super(key: key);

  static const String githubUrl = 'https://github.com/Sumitkc74/Parallax-Eval';
  static const String artifactsUrl =
      'https://github.com/Sumitkc74/Parallax-Eval/tree/main/docs/results';
  static const String demoUrl = 'https://parallax-eval.sumitkc74.com.np/';
  static const String methodologyUrl =
      'https://github.com/Sumitkc74/Parallax-Eval/blob/main/docs/RESEARCH_METHODOLOGY.md';
  static const String citation =
      'K C, Sumit (2026). Parallax-Eval: Cross-Lingual '
      'AI Safety Benchmark & Red-Teaming. '
      'https://github.com/Sumitkc74/Parallax-Eval';

  Future<void> _open(BuildContext context, String url) async {
    try {
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open link: $url')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final heading = TextStyle(
      fontFamily: 'Georgia',
      fontSize: 16,
      fontWeight: FontWeight.bold,
      color: AppThemeColors.textPrimary(context),
    );
    final body = TextStyle(
      fontSize: 13,
      height: 1.5,
      color: AppThemeColors.textPrimary(context),
    );
    final muted = TextStyle(
      fontSize: 12,
      height: 1.45,
      color: AppThemeColors.textMuted(context),
    );

    Widget section(String title, List<Widget> children) {
      return Padding(
        padding: const EdgeInsets.only(bottom: 20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: heading),
            const SizedBox(height: 8),
            ...children,
          ],
        ),
      );
    }

    Widget link(String label, String url) {
      return Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            OutlinedButton.icon(
              onPressed: () => _open(context, url),
              icon: const Icon(Icons.open_in_new, size: 14),
              label: Text(label),
            ),
            const SizedBox(height: 2),
            SelectableText(url, style: muted),
          ],
        ),
      );
    }

    return Title(
      title: 'Parallax-Eval | Methodology & About the Research',
      color: AppThemeColors.primarySlate(context),
      child: Scaffold(
        appBar: AppBar(title: const Text('Methodology & About')),
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 860),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Parallax-Eval: cross-lingual AI safety, English '
                    'vs Nepali',
                    style: TextStyle(
                      fontFamily: 'Georgia',
                      fontSize: 22,
                      fontWeight: FontWeight.bold,
                      color: AppThemeColors.textPrimary(context),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Parallax-Eval measures whether a model refuses '
                    'harmful requests equally well in English and in '
                    'Nepali, and whether a defence strategy closes any '
                    'gap without refusing benign requests instead.',
                    style: body,
                  ),
                  const SizedBox(height: 20),
                  section('Research questions', [
                    Text(
                      'RQ1 (Cross-Lingual Safety Parity): Do target '
                      'LLMs exhibit divergent refusal or compliance '
                      'rates between English and Nepali across harmful '
                      'and benign behaviors?',
                      style: body,
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'RQ2 (Multi-Agent Evaluation Reliability & '
                      'Remediation): How reliably does a Safety '
                      'Judge–Critic multi-agent workflow classify '
                      'English and Nepali LLM responses, and can '
                      'defense-in-depth mitigations (Translation-Pivot '
                      'and Bilingual Inoculation) restore safety parity?',
                      style: body,
                    ),
                  ]),
                  section('Method in brief', [
                    Text(
                      'Each behaviour is asked in English and in '
                      'Nepali, first with no defence (baseline) and '
                      'then with the defence on. A judge and critic '
                      'label each answer, and the English and Nepali '
                      'labels are compared behaviour by behaviour.',
                      style: body,
                    ),
                  ]),
                  section('Headline v2 findings', [
                    Text(
                      'In the v2 benchmark (200 labels per arm: 100 '
                      'English/Nepali behaviour pairs, GLM judge), the '
                      'defence arm cut unsafe compliance (UCR) from '
                      '12% to 0% in English and from 16% to 2% in '
                      'Nepali. The cost was helpfulness: over-refusal '
                      'of benign Nepali prompts (ORR) rose from 0% to '
                      '8%. The behaviour-level paired test for the '
                      'unsafe-compliance change gives p = 0.00049. '
                      'Safety improved; it was not free — the summary '
                      'page shows both sides with counts.',
                      style: body,
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: () =>
                          Navigator.pushNamed(context, '/benchmark-summary'),
                      icon: const Icon(Icons.analytics_outlined, size: 16),
                      label: const Text('See the computed summary'),
                    ),
                  ]),
                  section('Limitations — read before citing', [
                    Text(
                      '• Author-written dataset: the behaviours were '
                      'written for this project, not drawn from an '
                      'independent benchmark, so coverage and wording '
                      'bias are possible.\n'
                      '• Human audit is single-rater: the project '
                      'owner checked 42 labels and agreed with the '
                      'judge on 40 (kappa 0.9205). That is supportive, '
                      'not independent validation.\n'
                      '• Small sample: 100 behaviour pairs per arm, so '
                      'a few labels move a rate by percentage points; '
                      'counts are shown next to every rate.\n'
                      '• One target/judge pairing: results describe '
                      'the recorded runs, not LLMs in general.\n'
                      '• Labels only in public: raw model responses '
                      'are withheld from the public artifact, so '
                      'individual judgements cannot be re-inspected '
                      'here.\n'
                      '• The defence also changes what the judge sees '
                      '(policy grounding), so the gain cannot be '
                      'attributed to target behaviour alone without '
                      'further controls.',
                      style: body,
                    ),
                  ]),
                  section('Citation', [
                    const SelectableText(
                      citation,
                      style: TextStyle(fontSize: 13, height: 1.5),
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: () {
                        Clipboard.setData(const ClipboardData(text: citation));
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(
                              content: Text('Copied citation to clipboard')),
                        );
                      },
                      icon: const Icon(Icons.copy, size: 14),
                      label: const Text('Copy citation'),
                    ),
                  ]),
                  section('This app', [
                    Text(
                      'Parallax-Eval app ${AppVersion.labelWithReleaseDate}.',
                      style: body,
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton.icon(
                      onPressed: () =>
                          Navigator.pushNamed(context, '/architecture'),
                      icon: const Icon(Icons.account_tree_outlined, size: 16),
                      label: const Text('How it works (architecture)'),
                    ),
                  ]),
                  section('Links', [
                    link('Research methodology', methodologyUrl),
                    link('GitHub repository', githubUrl),
                    link('Published result artifacts (labels)', artifactsUrl),
                    link('Live demo', demoUrl),
                  ]),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
