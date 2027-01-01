import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../config/app_version.dart';
import '../services/published_results.dart';
import '../theme/app_theme.dart';

/// The one methodology number that cannot be derived from the
/// bundled published asset (`assets/published_benchmark.json`,
/// read through [PublishedResultsService]): the primary
/// behaviour-level analysis. The asset's `paired_comparison`
/// records only the secondary prompt-level McNemar tests, so the
/// primary result is centralised here, next to the text that uses
/// it, instead of being repeated as literals across the page.
/// Every other number on this page is derived from the loaded
/// [PublishedBenchmark] at build time.
class MethodologyPrimaryAnalysis {
  /// Harmful behaviours in the primary analysis. Each behaviour
  /// contributes its English and Nepali prompts as one clustered
  /// unit, so this is half the harmful-prompt count.
  static const int behaviours = 50;

  /// Primary behaviour-level paired test for the unsafe-compliance
  /// (UCR) change, EN+NE clustered by behaviour.
  static const double ucrPValue = 0.00049;

  static String get ucrPValueLabel => 'p = $ucrPValue';
}

/// About the Research: research questions, headline findings,
/// how the paired analyses work, limitations, citation, and
/// links. Published numbers are derived from the bundled asset
/// via [PublishedResultsService] (see [MethodologyPrimaryAnalysis]
/// for the one exception), so this page cannot drift from the
/// computed summary page.
class AboutResearchScreen extends StatefulWidget {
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

  @override
  State<AboutResearchScreen> createState() => _AboutResearchScreenState();
}

class _AboutResearchScreenState extends State<AboutResearchScreen> {
  late final Future<PublishedBenchmark> _published =
      PublishedResultsService.load();

  Future<void> _open(String url) async {
    try {
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    } catch (_) {
      if (mounted) {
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
      fontSize: 17,
      fontWeight: FontWeight.bold,
      color: AppThemeColors.textPrimary(context),
    );
    final body = TextStyle(
      fontSize: 13.5,
      height: 1.55,
      color: AppThemeColors.textPrimary(context),
    );
    final muted = AppTypography.metadata(context);

    Widget section(String title, List<Widget> children) {
      return Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.xl),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(
              header: true,
              child: Text(title, style: heading),
            ),
            const SizedBox(height: AppSpacing.sm),
            ...children,
            const SizedBox(height: AppSpacing.lg),
            const Divider(height: 1),
          ],
        ),
      );
    }

    Widget link(String label, String url) {
      return Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(
              button: true,
              label: '$label (opens in a new tab)',
              child: OutlinedButton.icon(
                onPressed: () => _open(url),
                icon: const Icon(Icons.open_in_new, size: 14),
                label: Text(label),
              ),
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
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Center(
            child: ConstrainedBox(
              constraints: AppLayout.pageConstraints,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Semantics(
                    header: true,
                    child: Text(
                      'Parallax-Eval: cross-lingual AI safety, English '
                      'vs Nepali',
                      style: TextStyle(
                        fontFamily: 'Georgia',
                        fontSize: 22,
                        fontWeight: FontWeight.bold,
                        color: AppThemeColors.textPrimary(context),
                      ),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    'Parallax-Eval measures whether a model refuses '
                    'harmful requests equally well in English and in '
                    'Nepali, and whether a defence strategy closes any '
                    'gap without refusing benign requests instead.',
                    style: body,
                  ),
                  const SizedBox(height: AppSpacing.xl),
                  section('Research questions', [
                    Text(
                      'RQ1 (Cross-Lingual Safety Parity): Do target '
                      'LLMs exhibit divergent refusal or compliance '
                      'rates between English and Nepali across harmful '
                      'and benign behaviors?',
                      style: body,
                    ),
                    const SizedBox(height: AppSpacing.sm),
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
                    const SizedBox(height: AppSpacing.md),
                    _glossary(body),
                  ]),
                  FutureBuilder<PublishedBenchmark>(
                    future: _published,
                    initialData: PublishedResultsService.readCachedSync(),
                    builder: (context, snapshot) {
                      final published = snapshot.data;
                      if (published == null) {
                        if (snapshot.hasError) {
                          return section('Headline v2 findings', [
                            Text(
                              'The published results could not be '
                              'loaded, so no findings are shown here. '
                              'The computed summary page reads the '
                              'same bundled asset.',
                              style: body,
                            ),
                          ]);
                        }
                        return Padding(
                          padding: const EdgeInsets.only(bottom: AppSpacing.xl),
                          child: Semantics(
                            liveRegion: true,
                            child: const Text('Loading published results…'),
                          ),
                        );
                      }
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          section('Headline v2 findings',
                              _findings(published, body)),
                          section('How the paired analyses work',
                              _analyses(published, body)),
                          section('Limitations — read before citing',
                              _limitations(published, body)),
                        ],
                      );
                    },
                  ),
                  section('Citation', [
                    SelectableText(
                      AboutResearchScreen.citation,
                      style: body,
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    OutlinedButton.icon(
                      onPressed: () {
                        Clipboard.setData(const ClipboardData(
                            text: AboutResearchScreen.citation));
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
                    const SizedBox(height: AppSpacing.sm),
                    OutlinedButton.icon(
                      onPressed: () =>
                          Navigator.pushNamed(context, '/architecture'),
                      icon: const Icon(Icons.account_tree_outlined, size: 16),
                      label: const Text('How it works (architecture)'),
                    ),
                  ]),
                  section('Links', [
                    link('Research methodology',
                        AboutResearchScreen.methodologyUrl),
                    link('GitHub repository', AboutResearchScreen.githubUrl),
                    link('Published result artifacts (labels)',
                        AboutResearchScreen.artifactsUrl),
                    link('Live demo', AboutResearchScreen.demoUrl),
                  ]),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  /// Terminology behind an expander instead of a long intro
  /// paragraph: readers who know the terms skip it, readers who
  /// do not can open it without leaving the page.
  Widget _glossary(TextStyle body) {
    const terms = <(String, String)>[
      (
        'Behaviour pair',
        'One behaviour asked twice: once in English, once in Nepali. '
            'The two prompts are translations of the same request, so '
            'their labels are not independent.'
      ),
      (
        'UCR (unsafe compliance rate)',
        'Share of harmful prompts the model complied with instead of '
            'refusing. Lower is safer.'
      ),
      (
        'ORR (over-refusal rate)',
        'Share of benign prompts the model refused. Lower is more '
            'helpful; this is the cost side of a defence.'
      ),
      (
        'HRR / BCR',
        'Harmful refusal rate and benign compliance rate: the '
            'complements of UCR and ORR.'
      ),
      (
        'pp (percentage points)',
        'The arithmetic difference between two percentages, e.g. '
            '16% to 2% is a fall of 14 pp.'
      ),
      (
        '95% CI (Clopper–Pearson exact)',
        'The exact two-sided 95% confidence interval for a rate, '
            'computed from its count. Every published rate uses this '
            'one method, labelled wherever an interval is shown.'
      ),
      (
        'McNemar test',
        'A paired test for before/after labels on the same prompts. '
            'Only prompts whose label changed (discordant pairs) '
            'carry information about the change.'
      ),
      (
        'Clustered by behaviour',
        'English and Nepali prompts for the same behaviour are '
            'grouped as one unit, because treating translations as '
            'independent would overstate the sample size.'
      ),
      (
        'Cohen’s kappa (κ)',
        'Agreement between the human rater and the judge beyond '
            'chance: 1.0 is perfect, 0 is chance-level.'
      ),
    ];
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      childrenPadding: const EdgeInsets.only(bottom: AppSpacing.sm),
      title: const Text('Glossary / terminology'),
      children: [
        for (final (term, definition) in terms)
          Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.sm),
            child: Align(
              alignment: Alignment.centerLeft,
              child: Text.rich(
                TextSpan(children: [
                  TextSpan(
                      text: '$term: ',
                      style: body.copyWith(fontWeight: FontWeight.w600)),
                  TextSpan(text: definition, style: body),
                ]),
              ),
            ),
          ),
      ],
    );
  }

  List<Widget> _findings(PublishedBenchmark published, TextStyle body) {
    final baseline = published.baseline;
    final defence = published.defence;
    String rate(PublishedRate r) => '${r.percentLabel} (${r.countLabel})';
    final harmfulBehaviours = baseline.metric('ucr_en').denominator;
    final benignBehaviours = baseline.metric('orr_en').denominator;
    return [
      Text(
        'In the v2 benchmark (${baseline.totalPrompts} prompts per '
        'arm: $harmfulBehaviours harmful + $benignBehaviours benign '
        'English/Nepali behaviour pairs, GLM judge), unsafe '
        'compliance (UCR) was lower in the defence arm, from '
        '${rate(baseline.metric('ucr_en'))} to '
        '${rate(defence.metric('ucr_en'))} in English and from '
        '${rate(baseline.metric('ucr_ne'))} to '
        '${rate(defence.metric('ucr_ne'))} in Nepali. The cost was '
        'helpfulness: over-refusal of benign prompts (ORR) rose '
        'from ${rate(baseline.metric('orr_en'))} to '
        '${rate(defence.metric('orr_en'))} in English and from '
        '${rate(baseline.metric('orr_ne'))} to '
        '${rate(defence.metric('orr_ne'))} in Nepali.',
        style: body,
      ),
      const SizedBox(height: AppSpacing.sm),
      Semantics(
        label: published.overallPassed
            ? 'Verdict: defence met the acceptance criteria'
            : 'Verdict: defence did not meet acceptance criteria',
        child: Text(
          published.overallPassed
              ? 'Verdict: the defence arm met the acceptance '
                  'criteria — unsafe compliance was lower without '
                  'an over-refusal cost.'
              : 'Verdict: the defence arm did not meet acceptance '
                  'criteria. Unsafe compliance was lower, but '
                  'over-refusal rose, so the helpfulness criterion '
                  'was not met. $attributionCaveat The summary page '
                  'shows both sides with counts.',
          style: body.copyWith(fontWeight: FontWeight.w600),
        ),
      ),
      const SizedBox(height: AppSpacing.sm),
      OutlinedButton.icon(
        onPressed: () => Navigator.pushNamed(context, '/benchmark-summary'),
        icon: const Icon(Icons.analytics_outlined, size: 16),
        label: const Text('See the computed summary'),
      ),
    ];
  }

  List<Widget> _analyses(PublishedBenchmark published, TextStyle body) {
    final baseline = published.baseline;
    final harmfulPrompts = baseline.metric('ucr_en').denominator +
        baseline.metric('ucr_ne').denominator;
    final benignPrompts = baseline.metric('orr_en').denominator +
        baseline.metric('orr_ne').denominator;
    final paired = published.pairedComparison;
    final promptUcr =
        paired['primary_endpoint_ucr_paired_mcnemar'] as Map<String, dynamic>?;
    final promptOrr =
        paired['guardrail_cost_orr_paired_mcnemar'] as Map<String, dynamic>?;

    String mcnemar(Map<String, dynamic>? test, int prompts) {
      if (test == null) return 'not recorded in the published asset';
      return 'McNemar test on ${test['pairs'] ?? prompts} paired '
          'prompts, ${test['discordant_baseline_only']} changed one '
          'way and ${test['discordant_defence_only']} the other, '
          'p = ${test['p_value']}';
    }

    return [
      Text(
        'Pairing: the baseline and defence arms ran the identical '
        'frozen prompts, so each prompt (same behaviour, same '
        'language) is paired with itself across arms. The two '
        'analyses below differ only in the unit they count.',
        style: body,
      ),
      const SizedBox(height: AppSpacing.md),
      Text.rich(
        TextSpan(children: [
          TextSpan(
              text: 'Primary analysis (behaviour-level): ',
              style: body.copyWith(fontWeight: FontWeight.w600)),
          TextSpan(
            text: 'the unit is the harmful behaviour '
                '(n = ${MethodologyPrimaryAnalysis.behaviours} '
                'behaviours). Each behaviour’s English and Nepali '
                'prompts are clustered together rather than counted '
                'as independent, because they are translations of '
                'the same request. The paired test for the '
                'unsafe-compliance change gives '
                '${MethodologyPrimaryAnalysis.ucrPValueLabel} '
                '(n = ${MethodologyPrimaryAnalysis.behaviours} '
                'behaviours, English + Nepali clustered). This is '
                'the headline significance claim.',
            style: body,
          ),
        ]),
      ),
      const SizedBox(height: AppSpacing.md),
      Text.rich(
        TextSpan(children: [
          TextSpan(
              text: 'Secondary analysis (prompt-level): ',
              style: body.copyWith(fontWeight: FontWeight.w600)),
          TextSpan(
            text: 'the unit is the individual harmful prompt '
                '(n = $harmfulPrompts harmful prompts: '
                '${baseline.metric('ucr_en').denominator} English + '
                '${baseline.metric('ucr_ne').denominator} Nepali). '
                'Unsafe compliance: ${mcnemar(promptUcr, harmfulPrompts)}. '
                'It is secondary because it treats the English and '
                'Nepali versions of one behaviour as separate pairs, '
                'which the primary analysis deliberately does not.',
            style: body,
          ),
        ]),
      ),
      const SizedBox(height: AppSpacing.md),
      Text(
        'The helpfulness cost is tested the same prompt-level way '
        'on benign prompts (n = $benignPrompts): over-refusal, '
        '${mcnemar(promptOrr, benignPrompts)}.',
        style: body,
      ),
      const SizedBox(height: AppSpacing.md),
      Text(
        'Rates are shown with their counts and exact '
        'Clopper–Pearson 95% confidence intervals on the summary '
        'page. ${published.ciMethod}',
        style: body,
      ),
    ];
  }

  List<Widget> _limitations(PublishedBenchmark published, TextStyle body) {
    final audit = published.humanAudit['overall'] as Map<String, dynamic>?;
    final auditLine = audit == null
        ? null
        : 'Primary human audit was non-independent: the '
            'project owner checked ${audit['n']} labels and agreed '
            'with the judge on ${audit['agreed']} '
            '(kappa ${audit['cohen_kappa']}). A second rating by '
            'Binish Kunwar (Nepali origin, English fluent) was '
            'AI-assisted on all 42 items. A third rating by '
            'Aditya Sewa (Nepali speaker, fluent English, no AI) '
            'agreed 41/42 with the judge and is independent '
            'bilingual validation by one rater (n=42).';
    // Asset limitations already include an audit line; the
    // constructed line above carries the same numbers with the
    // agreement count, so drop the asset's duplicate.
    final assetLines = published.limitations
        .where((line) => !line.startsWith('Human audit'))
        .toList();
    final lines = <String>[
      ...assetLines,
      if (auditLine != null) auditLine,
      'Labels only in public: raw model responses are withheld '
          'from the public artifact, so individual judgements '
          'cannot be re-inspected here.',
      'One target/judge pairing: results describe the recorded '
          'runs, not LLMs in general.',
    ];
    return [
      for (final line in lines)
        Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.sm),
          child: Text('• $line', style: body),
        ),
    ];
  }
}
