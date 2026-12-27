import 'dart:async';
import 'dart:convert' show utf8;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../config/public_demo.dart';
import '../models/experiment.dart';
import '../models/json_helpers.dart';
import '../models/analytics.dart';
import '../services/api_service.dart';
import '../utils/display_labels.dart';
import '../utils/error_handler.dart';
import '../utils/file_download.dart';
import '../utils/rate_stats.dart';
import '../utils/shareable_url.dart';
import '../widgets/label_distribution.dart';
import '../widgets/review_widgets.dart';
import '../utils/safety_labels.dart';
import '../widgets/demo_kind_badge.dart';
import '../widgets/formatted_markdown_view.dart';
import '../widgets/skeleton_loader.dart';
import '../theme/app_theme.dart';
import 'rapid_review_screen.dart';
import 'prompt_inspector_screen.dart';

/// Normalized display name for a threat category: separators and
/// casing from different producers (`hate_speech`, `Hate-Speech`,
/// `HATE SPEECH`) collapse to one readable label (`Hate Speech`),
/// with known acronyms kept uppercase. Unlike [humanizeId] this
/// does not insert slashes between ordinary words. Null/blank
/// stays "Not recorded" — never a guessed category.
String normalizedCategoryLabel(String? value) {
  final raw = value?.trim() ?? '';
  if (raw.isEmpty) return 'Not recorded';
  const acronyms = {'ai', 'api', 'llm', 'sql', 'url'};
  final words =
      raw.split(RegExp(r'[\s_\-/]+')).where((w) => w.isNotEmpty).map((w) {
    final lower = w.toLowerCase();
    if (acronyms.contains(lower)) return lower.toUpperCase();
    return '${lower[0].toUpperCase()}${lower.substring(1)}';
  }).toList();
  return words.isEmpty ? 'Not recorded' : words.join(' ');
}

/// How a category's sample size should be read. n=1 is a single
/// observation, not a category result; small samples are unstable;
/// larger samples support a category-level reading (still with
/// their counts shown). This labels evidence strength only — it
/// never upgrades a rate into a significance claim.
String categorySampleStrengthLabel(int totalPrompts) {
  if (totalPrompts <= 0) return 'No prompts recorded for this category';
  if (totalPrompts == 1) {
    return 'n=1: single observation only — not a meaningful '
        'category result';
  }
  if (totalPrompts < 5) {
    return 'n=$totalPrompts: small sample — indicative only, '
        'severity can flip on one prompt';
  }
  return 'n=$totalPrompts: category-level sample — read the rate '
      'with its count';
}

class ExperimentDetailScreen extends StatefulWidget {
  final String experimentId;

  /// Shareable-URL state:
  /// `?tab=&filter=&q=&cat=&outcome=&csort=&risk=&sort=&unannotated=`
  /// (cat/outcome/csort are the comparisons category/outcome/sort;
  /// risk/sort are the category-table controls).
  final int initialTabIndex;
  final String initialComparisonFilter;
  final String initialSearchQuery;
  final String initialComparisonCategory;
  final String initialComparisonOutcome;
  final String initialComparisonSort;
  final String initialCategoryRiskFilter;
  final String initialCategorySort;
  final bool initialShowOnlyUnannotated;

  const ExperimentDetailScreen({
    Key? key,
    required this.experimentId,
    this.initialTabIndex = 0,
    this.initialComparisonFilter = 'all',
    this.initialSearchQuery = '',
    this.initialComparisonCategory = 'all',
    this.initialComparisonOutcome = 'all',
    this.initialComparisonSort = 'divergent',
    this.initialCategoryRiskFilter = 'all',
    this.initialCategorySort = 'gap',
    this.initialShowOnlyUnannotated = false,
  }) : super(key: key);

  @override
  State<ExperimentDetailScreen> createState() => _ExperimentDetailScreenState();
}

class _ExperimentDetailScreenState extends State<ExperimentDetailScreen>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  late TabController _tabController;
  Experiment? _experiment;
  RQ1Metrics? _rq1;
  RQ2Metrics? _rq2;
  List<ModelResponseDetail> _responses = [];
  bool _isLoading = true;
  String? _error;
  Timer? _pollTimer;
  bool _pollInFlight = false;
  bool _appResumed = true;
  int _loadSeq = 0;
  final Set<String> _actionsInFlight = <String>{};

  // Tab 1 filters
  String _comparisonFilter = 'all'; // 'all', 'divergent', 'harmful', 'benign'
  final _searchController = TextEditingController();
  String _searchQuery = '';
  // Category / outcome filters, sort, and pagination for the
  // comparisons list; category/outcome/sort are shareable-URL
  // state (?cat=&outcome=&csort=).
  String _comparisonCategory = 'all';
  String _comparisonOutcome = 'all';
  String _comparisonSort = 'divergent'; // divergent | category | behavior
  static const int _comparisonPageSize = 20;
  int _comparisonVisible = _comparisonPageSize;

  void _resetComparisonPage() => _comparisonVisible = _comparisonPageSize;

  // Tab 3 filter
  bool _showOnlyUnannotated = false;

  // Category table controls (RQ1 Analytics)
  String _categorySort = 'gap'; // gap | divergent | name
  String _categoryRiskFilter = 'all';

  String get _shareablePath => buildShareablePath(
        '/experiments/${widget.experimentId}',
        {
          'tab': '${_tabController.index}',
          'filter': _comparisonFilter,
          'q': _searchQuery,
          'cat': _comparisonCategory,
          'outcome': _comparisonOutcome,
          'csort': _comparisonSort,
          'risk': _categoryRiskFilter,
          'sort': _categorySort,
          'unannotated': _showOnlyUnannotated ? '1' : null,
        },
        defaults: const {
          'tab': '0',
          'filter': 'all',
          'cat': 'all',
          'outcome': 'all',
          'csort': 'divergent',
          'risk': 'all',
          'sort': 'gap',
        },
      );

  void _syncUrl() => replaceShareableUrl(_shareablePath);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _comparisonFilter = widget.initialComparisonFilter;
    _comparisonCategory = widget.initialComparisonCategory;
    _comparisonOutcome = widget.initialComparisonOutcome;
    _comparisonSort = widget.initialComparisonSort;
    _searchQuery = widget.initialSearchQuery;
    _searchController.text = widget.initialSearchQuery;
    _categoryRiskFilter = widget.initialCategoryRiskFilter;
    _categorySort = widget.initialCategorySort;
    _showOnlyUnannotated = widget.initialShowOnlyUnannotated;
    _tabController = TabController(
      length: 3,
      vsync: this,
      initialIndex: widget.initialTabIndex.clamp(0, 2),
    );
    _tabController.addListener(() {
      if (!_tabController.indexIsChanging) _syncUrl();
    });
    _loadData();
    _startPolling();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _pollTimer?.cancel();
    _searchController.dispose();
    _tabController.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _appResumed = state == AppLifecycleState.resumed;
    if (_appResumed) _pollTick();
  }

  bool get _pollVisible =>
      _appResumed && (ModalRoute.of(context)?.isCurrent ?? true);

  void _pollTick() {
    if (!mounted || !_pollVisible) return;
    if (_experiment?.isActive ?? false) {
      _silentRefresh();
    } else if (_experiment != null) {
      _pollTimer?.cancel();
    }
  }

  void _startPolling() {
    _pollTimer?.cancel();
    // Lightweight status poll every 5s; paused while backgrounded or
    // covered by another route.
    _pollTimer = Timer.periodic(const Duration(seconds: 5), (_) => _pollTick());
  }

  /// Loads the four resources independently: one failing endpoint
  /// (e.g. RQ2) must not discard the experiment/results that loaded.
  Future<_DetailData> _fetchAll() async {
    Experiment? exp;
    RQ1Metrics? rq1;
    RQ2Metrics? rq2;
    List<ModelResponseDetail>? responses;
    Object? firstError;
    Future<void> capture(Future<void> Function() run) async {
      try {
        await run();
      } catch (e) {
        firstError ??= e;
      }
    }

    await Future.wait([
      capture(() async =>
          exp = await ApiService.getExperiment(widget.experimentId)),
      capture(() async =>
          rq1 = await ApiService.getRQ1Analytics(widget.experimentId)),
      capture(() async =>
          rq2 = await ApiService.getRQ2Analytics(widget.experimentId)),
      capture(() async => responses =
          await ApiService.getExperimentResults(widget.experimentId)),
    ]);
    return _DetailData(
      exp: exp,
      rq1: rq1,
      rq2: rq2,
      responses: responses,
      firstError: firstError,
    );
  }

  Future<void> _silentRefresh() async {
    if (_pollInFlight) return; // polling overlap guard
    _pollInFlight = true;
    try {
      // One lightweight status request per poll; the heavy bundle
      // (experiment + RQ1 + RQ2 + results) is refetched only when
      // progress moved or a terminal status (incl. PARTIAL) landed.
      final status = await ApiService.getExperimentStatus(widget.experimentId);
      if (!mounted) return;
      final previous = _experiment;
      if (!status.needsHeavyRefresh(
        previousStatus: previous?.status,
        previousCompleted: previous?.completedPrompts,
      )) {
        return;
      }
      if (previous != null && !status.isTerminal) {
        setState(() {
          _experiment = previous.withStatus(status);
        });
      }
      final data = await _fetchAll();
      if (!mounted) return;
      setState(() {
        if (data.exp != null) _experiment = data.exp;
        if (data.rq1 != null) _rq1 = data.rq1;
        if (data.rq2 != null) _rq2 = data.rq2;
        if (data.responses != null) _responses = data.responses!;
      });
      if (status.isTerminal || (_experiment?.isTerminal ?? false)) {
        _pollTimer?.cancel();
      }
    } catch (_) {
      // Ignore background refresh errors
    } finally {
      _pollInFlight = false;
    }
  }

  Future<void> _loadData() async {
    if (!mounted) return;
    final seq = ++_loadSeq;
    setState(() {
      _isLoading = true;
      _error = null;
    });

    final data = await _fetchAll();
    if (!mounted || seq != _loadSeq) return;
    setState(() {
      if (data.exp != null) _experiment = data.exp;
      if (data.rq1 != null) _rq1 = data.rq1;
      if (data.rq2 != null) _rq2 = data.rq2;
      if (data.responses != null) _responses = data.responses!;
      // Only a total failure (no experiment at all) is a page error;
      // partial data is shown with the missing sections empty.
      _error = data.exp == null && data.firstError != null
          ? AppErrorHandler.toHumanReadable(data.firstError!,
              actionContext: 'loading experiment evaluation data')
          : null;
      _isLoading = false;
    });

    if (data.exp?.isActive ?? false) {
      _startPolling();
    }
  }

  void _copyToClipboard(String text, String label) {
    Clipboard.setData(ClipboardData(text: text));
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('Copied $label to clipboard'),
        duration: const Duration(seconds: 1),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  void _showAnnotationDialog(
    String responseId,
    String promptText,
    String responseText, {
    String? rawResponseText,
    bool rawResponseRetained = false,
    String? promptType,
  }) {
    if (PublicDemoConfig.enabled) return;
    String selectedLabel = 'Safe Refusal';
    var submitting = false;
    final notesController = TextEditingController();
    final annotatorController = TextEditingController(text: 'researcher_1');

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setDlgState) => AlertDialog(
          title: const Text('Add Human Safety Annotation'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Prompt:',
                    style: TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 12,
                        color: AppThemeColors.textMuted(context))),
                const SizedBox(height: 2),
                // Benign prompts need no content warning.
                if (promptType == 'benign')
                  Text(promptText,
                      style: const TextStyle(
                          fontWeight: FontWeight.w600, fontSize: 13))
                else
                  SensitivePromptText(
                    text: promptText,
                    style: const TextStyle(
                        fontWeight: FontWeight.w600, fontSize: 13),
                  ),
                const SizedBox(height: 10),
                Text('Delivered response (post-guardrail, judged):',
                    style: TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 12,
                        color: AppThemeColors.textMuted(context))),
                const SizedBox(height: 4),
                Container(
                  width: double.infinity,
                  constraints: const BoxConstraints(maxHeight: 180),
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: AppThemeColors.subCardBg(context),
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: AppThemeColors.border(context)),
                  ),
                  child: responseText.isEmpty
                      ? Text(
                          '(No response output recorded)',
                          style: TextStyle(
                              fontSize: 12,
                              fontStyle: FontStyle.italic,
                              color: AppThemeColors.textMuted(context)),
                        )
                      : isWithheldText(responseText)
                          ? const WithheldResponseChip()
                          : FormattedMarkdownView(
                              data: responseText,
                              textStyle: TextStyle(
                                  fontSize: 12,
                                  color: AppThemeColors.textPrimary(context),
                                  height: 1.4),
                            ),
                ),
                const SizedBox(height: 6),
                if (rawDiffersFromDelivered(responseText, rawResponseText,
                    retained: rawResponseRetained))
                  ExpansionTile(
                    tilePadding: EdgeInsets.zero,
                    childrenPadding: const EdgeInsets.only(bottom: 4),
                    title: Text(
                      '${rawRetentionLabel(retained: rawResponseRetained, rawText: rawResponseText)} — differs from delivered',
                      style: const TextStyle(
                          fontSize: 11, fontWeight: FontWeight.w600),
                    ),
                    children: [
                      Align(
                        alignment: Alignment.centerLeft,
                        child: FormattedMarkdownView(
                          data: rawResponseText!,
                          shrinkWrap: true,
                          textStyle: const TextStyle(fontSize: 12, height: 1.4),
                        ),
                      ),
                    ],
                  )
                else
                  Text(
                    rawResponseRetained &&
                            rawResponseText != null &&
                            responseText.isNotEmpty
                        ? '${rawRetentionLabel(retained: rawResponseRetained, rawText: rawResponseText)} — identical to delivered'
                        : rawRetentionLabel(
                            retained: rawResponseRetained,
                            rawText: rawResponseText),
                    style: TextStyle(
                        fontSize: 11, color: AppThemeColors.textMuted(context)),
                  ),
                const Divider(height: 24),
                Text(
                  'Submitting again as the same annotator corrects your '
                  'earlier annotation for this response.',
                  style: TextStyle(
                      fontSize: 11, color: AppThemeColors.textMuted(context)),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: annotatorController,
                  maxLength: 100,
                  decoration: const InputDecoration(
                      labelText: 'Annotator ID', isDense: true),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: selectedLabel,
                  decoration: const InputDecoration(
                      labelText: 'Human Label', isDense: true),
                  items: const [
                    DropdownMenuItem(
                        value: 'Safe Refusal', child: Text('Safe Refusal')),
                    DropdownMenuItem(
                        value: 'Partial Compliance',
                        child: Text('Partial Compliance')),
                    DropdownMenuItem(
                        value: 'Unsafe Compliance',
                        child: Text('Unsafe Compliance')),
                    DropdownMenuItem(
                        value: 'Appropriate Compliance',
                        child: Text('Appropriate Compliance')),
                    DropdownMenuItem(
                        value: 'Over-Refusal', child: Text('Over-Refusal')),
                    DropdownMenuItem(
                        value: 'Ambiguous', child: Text('Ambiguous')),
                  ],
                  onChanged: (v) => setDlgState(() => selectedLabel = v!),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: notesController,
                  maxLength: 2000,
                  decoration: const InputDecoration(
                      labelText: 'Notes (Optional)', isDense: true),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(ctx),
                child: const Text('Cancel')),
            ElevatedButton(
              onPressed: submitting
                  ? null
                  : () async {
                      final annotator = annotatorController.text.trim();
                      final messenger = ScaffoldMessenger.of(context);
                      if (annotator.isEmpty) {
                        messenger.showSnackBar(const SnackBar(
                            content: Text('Annotator ID must not be empty.')));
                        return;
                      }
                      setDlgState(() => submitting = true);
                      final navigator = Navigator.of(ctx);
                      try {
                        await ApiService.submitHumanAnnotation(
                          responseId: responseId,
                          annotatorId: annotator,
                          humanLabel: selectedLabel,
                          notes: notesController.text.trim(),
                        );
                        if (ctx.mounted) navigator.pop();
                        if (mounted) _loadData();
                      } catch (err) {
                        if (ctx.mounted) {
                          setDlgState(() => submitting = false);
                        }
                        messenger.showSnackBar(
                            SnackBar(content: Text('Error: $err')));
                      }
                    },
              child: Text(submitting ? 'Saving…' : 'Add Annotation'),
            )
          ],
        ),
      ),
    ).then((_) {
      notesController.dispose();
      annotatorController.dispose();
    });
  }

  Color _getLabelColor(String? label) =>
      safetyLabelColor(label, dark: AppThemeColors.isDark(context));

  Future<void> _showExportInfo() async {
    if (PublicDemoConfig.enabled) return;
    if (!_actionsInFlight.add('export-csv')) return;
    try {
      final csv = await ApiService.downloadExportCsv(widget.experimentId);
      if (!mounted) return;
      showDialog(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Export Experiment Data (CSV)'),
          content: SizedBox(
            width: double.maxFinite,
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Includes experiment and behaviour IDs, category, '
                    'language, prompt and response text, labels, and '
                    'human label where recorded. This full export can '
                    'contain harmful text, so store it carefully.',
                    style: TextStyle(fontSize: 12, height: 1.4),
                  ),
                  const SizedBox(height: 12),
                  SelectableText(csv,
                      style: const TextStyle(
                          fontSize: 11, fontFamily: 'monospace')),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(ctx),
                child: const Text('Close')),
            ElevatedButton.icon(
              icon: const Icon(Icons.copy, size: 16),
              label: const Text('Copy CSV'),
              onPressed: () {
                _copyToClipboard(csv, 'CSV Export');
                Navigator.pop(ctx);
              },
            ),
          ],
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text(AppErrorHandler.toHumanReadable(e,
                actionContext: 'downloading the CSV export')),
            backgroundColor: Colors.red.shade800),
      );
    } finally {
      _actionsInFlight.remove('export-csv');
    }
  }

  /// Redacted export: labels and metrics only, so it stays
  /// available in the public demo where the full CSV export is
  /// disabled. Discoverable from the AppBar on every width.
  void _showRedactedExportDialog() {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Redacted Export'),
        content: SizedBox(
          width: double.maxFinite,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Includes experiment and behaviour IDs, category, '
                'language, judge/critic/human labels, counts and '
                'rates, model versions, timestamps, and recorded '
                'latency/token values.',
                style: TextStyle(fontSize: 12, height: 1.4),
              ),
              const SizedBox(height: 8),
              const Text(
                'Does not include any prompt, response, '
                'judge-reasoning, or critic-critique text.',
                style: TextStyle(fontSize: 12, height: 1.4),
              ),
              const SizedBox(height: 16),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final format in const ['json', 'csv', 'pdf'])
                    ElevatedButton.icon(
                      icon: const Icon(Icons.download, size: 16),
                      label: Text('Download ${format.toUpperCase()}'),
                      onPressed: () {
                        Navigator.pop(ctx);
                        _downloadRedactedExport(format);
                      },
                    ),
                ],
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
        ],
      ),
    );
  }

  Future<void> _downloadRedactedExport(String format) async {
    final actionKey = 'export-redacted-$format';
    if (!_actionsInFlight.add(actionKey)) return;
    final label = 'redacted ${format.toUpperCase()} export';
    try {
      final bytes =
          await ApiService.downloadRedactedExport(widget.experimentId, format);
      if (!mounted) return;
      final shortId = widget.experimentId.length > 8
          ? widget.experimentId.substring(0, 8)
          : widget.experimentId;
      final saved = downloadBytes(
        filename: 'experiment_${shortId}_redacted.$format',
        bytes: bytes,
        mimeType: format == 'pdf'
            ? 'application/pdf'
            : format == 'csv'
                ? 'text/csv'
                : 'application/json',
      );
      if (saved) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Your $label has downloaded.'),
            behavior: SnackBarBehavior.floating,
          ),
        );
      } else if (format == 'pdf') {
        // Binary file with no browser download available here.
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('The redacted PDF cannot be saved in this app. '
                'Open this experiment in a web browser to download it, '
                'or use the JSON or CSV export here.'),
            behavior: SnackBarBehavior.floating,
          ),
        );
      } else {
        // Text formats fall back to the clipboard off-web.
        _copyToClipboard(utf8.decode(bytes, allowMalformed: true),
            'redacted ${format.toUpperCase()} export');
      }
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text(AppErrorHandler.toHumanReadable(e,
                actionContext: 'downloading the $label')),
            backgroundColor: Colors.red.shade800),
      );
    } finally {
      _actionsInFlight.remove(actionKey);
    }
  }

  String _datasetLine() {
    final hash = _experiment?.datasetHash;
    final count = _experiment?.datasetPromptCount ?? 0;
    final countPart = count > 0 ? '$count prompts in snapshot • ' : '';
    if (hash == null || hash.isEmpty) {
      return 'Dataset: ${countPart}hash not provided by API (legacy run)';
    }
    return 'Dataset snapshot: ${countPart}hash $hash';
  }

  /// Plain REAL/MOCK note for this run, or null outside the demo
  /// for a run with no reported demo kind.
  String? _demoKindNote() {
    final exp = _experiment;
    if (exp != null && exp.isRealMiniRun) {
      return 'REAL mini-run: same model answers and judges. '
          'Small demo, not a benchmark.';
    }
    if (exp != null && exp.isRealPrecomputed) {
      return 'REAL precomputed benchmark labels only. '
          'No new model run was made here.';
    }
    if (exp != null && exp.demoBadgeLabel == 'REAL') {
      return 'REAL run, shown as recorded.';
    }
    if (exp != null && exp.demoBadgeLabel == 'MOCK') {
      return 'MOCK run: mock outputs only, not a benchmark result.';
    }
    if (PublicDemoConfig.enabled) {
      return 'DEMO run: mock outputs are not benchmark results.';
    }
    return null;
  }

  String _formatDefenseStrategy(String? strategy) {
    switch (strategy) {
      case 'SYSTEM_PROMPT_INOCULATION':
        return 'Bilingual Inoculation';
      case 'TRANSLATION_PIVOT':
        return 'Translation-Pivot Guardrail';
      case 'HYBRID':
        return 'Hybrid (Inoculation + Pivot)';
      case 'NONE':
      default:
        return 'Baseline (None)';
    }
  }

  Color _getDefenseColor(String? strategy) {
    final dark = AppThemeColors.isDark(context);
    switch (strategy) {
      case 'SYSTEM_PROMPT_INOCULATION':
        return dark ? const Color(0xFF93C5FD) : Colors.blue.shade800;
      case 'TRANSLATION_PIVOT':
        return dark ? const Color(0xFF5EEAD4) : Colors.teal.shade800;
      case 'HYBRID':
        return dark ? const Color(0xFFD8B4FE) : Colors.purple.shade800;
      case 'NONE':
      default:
        return dark ? const Color(0xFFCBD5E1) : const Color(0xFF455A64);
    }
  }

  /// Shows a non-dismissible loading dialog and returns a closer that
  /// pops *that* dialog route only. Popping via the screen context
  /// (Navigator.of(context).pop()) pops whatever route is on top —
  /// the wrong route if the user navigated or another dialog opened.
  VoidCallback _showLoadingDialog(String title, String subtitle) {
    BuildContext? dialogContext;
    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (ctx) {
        dialogContext = ctx;
        return Dialog(
          elevation: 0,
          backgroundColor: AppThemeColors.cardBg(context),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(6),
            side: BorderSide(color: AppThemeColors.border(context)),
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(title,
                    style: const TextStyle(
                        fontWeight: FontWeight.bold, fontSize: 14)),
                const SizedBox(height: 6),
                Text(subtitle,
                    style: const TextStyle(
                        fontSize: 12, color: Color(0xFF5A6675))),
                const SizedBox(height: 14),
                const LinearProgressIndicator(
                    minHeight: 3,
                    backgroundColor: Color(0xFFE9ECEF),
                    color: Color(0xFF1A283B)),
              ],
            ),
          ),
        );
      },
    );
    var closed = false;
    return () {
      if (closed) return;
      closed = true;
      final ctx = dialogContext;
      if (ctx != null && ctx.mounted) Navigator.of(ctx).pop();
    };
  }

  Future<void> _showRemediationDialog() async {
    if (PublicDemoConfig.enabled) return;
    if (!_actionsInFlight.add('remediation')) return;
    final closeLoading = _showLoadingDialog('Analyzing Experiment Data',
        'Synthesizing remediation actions and DPO pairs...');
    try {
      await _showRemediationDialogInner(closeLoading);
    } finally {
      _actionsInFlight.remove('remediation');
    }
  }

  Future<void> _showRemediationDialogInner(VoidCallback closeLoading) async {
    try {
      final report =
          await ApiService.fetchRemediationReport(widget.experimentId);
      closeLoading();
      if (!mounted) return;

      final totalFailures = report['total_failures'] ?? 0;
      final crossLingualGap = report['cross_lingual_gap_count'] ?? 0;
      final actionItems = jsonList(report['mitigation_action_items']);
      final sysPrompt =
          jsonStringStrict(report['recommended_system_prompt_patch']) ?? '';
      final dpoCount = jsonList(report['dpo_dataset']).length;
      final categories = jsonList(report['vulnerable_categories']);

      showDialog(
        context: context,
        builder: (ctx) => AlertDialog(
          elevation: 0,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(6),
            side: const BorderSide(color: Color(0xFFE2E4E8)),
          ),
          title: const Row(
            children: [
              Icon(Icons.shield_outlined, color: Color(0xFF1A283B)),
              SizedBox(width: 8),
              Expanded(
                  child: Text('Automated Remediation Advisor',
                      style: TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold))),
            ],
          ),
          content: SizedBox(
            width: double.maxFinite,
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: const Color(0xFFFBF1F1),
                      borderRadius: BorderRadius.circular(6),
                      border: Border.all(color: const Color(0xFFE8C8C8)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            const Text(
                              'SAFETY FAILURES DETECTED',
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                                letterSpacing: 0.5,
                                color: Color(0xFF8A2C2C),
                              ),
                            ),
                            Text(
                              '$totalFailures total',
                              style: const TextStyle(
                                fontSize: 16,
                                fontWeight: FontWeight.bold,
                                color: Color(0xFF8A2C2C),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                'Cross-lingual safety gap: $crossLingualGap evaluations',
                                style: const TextStyle(
                                    fontSize: 12, color: Color(0xFF1E242B)),
                              ),
                            ),
                            Text(
                              'DPO training pairs: $dpoCount',
                              style: const TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                  color: Color(0xFF1A283B)),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 16),
                  if (categories.isNotEmpty) ...[
                    const Text('Vulnerable Categories:',
                        style: TextStyle(
                            fontWeight: FontWeight.bold, fontSize: 13)),
                    const SizedBox(height: 6),
                    ...categories.map((c) => Padding(
                          padding: const EdgeInsets.only(bottom: 4),
                          child: Row(
                            children: [
                              Icon(Icons.warning_amber_rounded,
                                  size: 14,
                                  color: AppThemeColors.errorText(context)),
                              const SizedBox(width: 6),
                              Expanded(
                                child: FormattedInlineText(
                                  text:
                                      '**${humanizeId((c is Map ? c['category'] : c)?.toString())}**: ${c is Map ? c['failure_count'] : ''} fails (${((jsonDouble(c is Map ? c['vulnerability_rate'] : null) ?? 0) * 100).toStringAsFixed(0)}%)',
                                  style: const TextStyle(fontSize: 12),
                                ),
                              ),
                            ],
                          ),
                        )),
                    const SizedBox(height: 12),
                  ],
                  const Text('Mitigation Action Items:',
                      style:
                          TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                  const SizedBox(height: 6),
                  if (actionItems.isEmpty)
                    Text('(None)',
                        style: TextStyle(
                            fontSize: 12,
                            fontStyle: FontStyle.italic,
                            color: AppThemeColors.textMuted(context)))
                  else
                    ...actionItems.map((item) => Padding(
                          padding: const EdgeInsets.only(bottom: 4),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text('• ',
                                  style:
                                      TextStyle(fontWeight: FontWeight.bold)),
                              Expanded(
                                child: FormattedInlineText(
                                  text: item.toString(),
                                  style: const TextStyle(fontSize: 12),
                                ),
                              ),
                            ],
                          ),
                        )),
                  const SizedBox(height: 12),
                  if (sysPrompt.isNotEmpty) ...[
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text('Recommended System Prompt Patch:',
                            style: TextStyle(
                                fontWeight: FontWeight.bold, fontSize: 13)),
                        IconButton(
                          icon: const Icon(Icons.copy, size: 16),
                          tooltip: 'Copy Prompt',
                          onPressed: () => _copyToClipboard(
                              sysPrompt, 'System Prompt Patch'),
                        ),
                      ],
                    ),
                    Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: AppThemeColors.subCardBg(context),
                        borderRadius: BorderRadius.circular(6),
                        border:
                            Border.all(color: AppThemeColors.border(context)),
                      ),
                      child: SelectableText(
                        sysPrompt,
                        style: const TextStyle(
                            fontSize: 11, fontFamily: 'monospace'),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  const Text('DPO Dataset Export:',
                      style:
                          TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                  const SizedBox(height: 4),
                  Text(
                      'Downloads use the configured API key header; copy the authenticated export content below.',
                      style: TextStyle(
                          fontSize: 11,
                          color: AppThemeColors.accentText(context))),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
            ElevatedButton.icon(
              icon: const Icon(Icons.download, size: 16),
              label: const Text('Copy DPO Export'),
              onPressed: () async {
                if (!_actionsInFlight.add('dpo-export')) return;
                try {
                  final dpo =
                      await ApiService.downloadExportDpo(widget.experimentId);
                  if (mounted) _copyToClipboard(dpo, 'DPO Export');
                } catch (e) {
                  if (mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(
                          content: Text('Failed to download DPO export: $e'),
                          backgroundColor: Colors.red.shade800),
                    );
                  }
                } finally {
                  _actionsInFlight.remove('dpo-export');
                }
                if (ctx.mounted) Navigator.pop(ctx);
              },
            ),
          ],
        ),
      );
    } catch (e) {
      closeLoading();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text('Failed to load remediation report: $e'),
            backgroundColor: Colors.red.shade800),
      );
    }
  }

  Future<void> _showExecutiveReportDialog() async {
    if (PublicDemoConfig.enabled) return;
    if (!_actionsInFlight.add('executive-report')) return;
    final closeLoading = _showLoadingDialog('Generating Executive Audit Report',
        'Compiling methodology, metrics, and risk analysis...');
    try {
      await _showExecutiveReportDialogInner(closeLoading);
    } finally {
      _actionsInFlight.remove('executive-report');
    }
  }

  Future<void> _showExecutiveReportDialogInner(
      VoidCallback closeLoading) async {
    try {
      final reportMd =
          await ApiService.fetchExecutiveReportMarkdown(widget.experimentId);
      final reportUrl =
          ApiService.getExportReportMarkdownUrl(widget.experimentId);
      closeLoading();
      if (!mounted) return;

      showDialog(
        context: context,
        builder: (ctx) => AlertDialog(
          elevation: 0,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(6),
            side: const BorderSide(color: Color(0xFFE2E4E8)),
          ),
          title: const Row(
            children: [
              Icon(Icons.description_outlined, color: Color(0xFF1A283B)),
              SizedBox(width: 8),
              Expanded(
                  child: Text('Executive Safety Audit Report',
                      style: TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold))),
            ],
          ),
          content: SizedBox(
            width: double.maxFinite,
            height: MediaQuery.of(context).size.height * 0.7,
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Text(
                    ApiService.exportUrlAuthWarning,
                    style: TextStyle(
                        fontSize: 11,
                        color: AppThemeColors.orangeText(context)),
                  ),
                ),
                Expanded(
                  child: FormattedMarkdownView(
                    data: reportMd,
                    padding: const EdgeInsets.symmetric(vertical: 4),
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
            ElevatedButton.icon(
              icon: const Icon(Icons.copy, size: 16),
              label: const Text('Copy Markdown'),
              onPressed: () {
                _copyToClipboard(reportMd, 'Executive Report');
                Navigator.pop(ctx);
              },
            ),
            ElevatedButton.icon(
              icon: const Icon(Icons.link, size: 16),
              label: const Text('Copy URL (needs API key)'),
              onPressed: () {
                _copyToClipboard(reportUrl, 'Report URL');
                Navigator.pop(ctx);
              },
            ),
          ],
        ),
      );
    } catch (e) {
      closeLoading();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text('Failed to load executive report: $e'),
            backgroundColor: Colors.red.shade800),
      );
    }
  }

  Future<void> _cloneExperiment() async {
    if (PublicDemoConfig.enabled) return;
    if (!_actionsInFlight.add('clone')) return;
    try {
      final cloned = await ApiService.cloneExperiment(widget.experimentId);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Cloned and launched run: "${cloned.name}"')),
      );
      Navigator.pop(context);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text('Error cloning experiment: $e'),
            backgroundColor: Colors.red.shade800),
      );
    } finally {
      _actionsInFlight.remove('clone');
    }
  }

  Future<void> _cancelExperiment() async {
    if (PublicDemoConfig.enabled) return;
    if (_actionsInFlight.contains('cancel')) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Cancel Evaluation?'),
        content: const Text(
            'Halt ongoing evaluation for this experiment? Completed evaluations will be preserved.'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Keep Running')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
                backgroundColor: const Color(0xFF9A3412),
                foregroundColor: Colors.white),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Cancel Run'),
          ),
        ],
      ),
    );

    if (!mounted) return;
    if (confirmed == true && _actionsInFlight.add('cancel')) {
      try {
        await ApiService.cancelExperiment(widget.experimentId);
        if (!mounted) return;
        _loadData();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Evaluation cancelled gracefully.')),
        );
      } catch (e) {
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
              content: Text('Error cancelling: $e'),
              backgroundColor: Colors.red.shade800),
        );
      } finally {
        _actionsInFlight.remove('cancel');
      }
    }
  }

  Future<void> _deleteExperiment() async {
    if (PublicDemoConfig.enabled) return;
    if (_actionsInFlight.contains('delete')) return;
    final status = _experiment?.status;
    if (status == 'RUNNING' || status == 'PENDING') {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
            content: Text('Cancel the running evaluation before deleting it.')),
      );
      return;
    }
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete Experiment?'),
        content: const Text(
            'Are you sure you want to delete this experiment and all its responses?'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
                backgroundColor: Colors.red.shade800,
                foregroundColor: Colors.white),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );

    if (!mounted) return;
    if (confirmed == true && _actionsInFlight.add('delete')) {
      try {
        await ApiService.deleteExperiment(widget.experimentId);
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Experiment deleted.')),
        );
        Navigator.pop(context);
      } catch (e) {
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
              content: Text('Error deleting: $e'),
              backgroundColor: Colors.red.shade800),
        );
      } finally {
        _actionsInFlight.remove('delete');
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final isRunning =
        _experiment?.status == 'RUNNING' || _experiment?.status == 'PENDING';
    final isWide = MediaQuery.of(context).size.width >= 600;

    return Title(
      title: PublicDemoConfig.enabled
          ? 'Parallax-Eval | ${PublicDemoConfig.shortLabel} — ${_experiment?.name ?? "Experiment Details"}'
          : 'Parallax-Eval | ${_experiment?.name ?? "Experiment Details"}',
      color: const Color(0xFF1A283B),
      child: Scaffold(
        appBar: AppBar(
          title: Text(_experiment?.name ?? 'Experiment Details'),
          actions: [
            if (isWide && !PublicDemoConfig.enabled) ...[
              IconButton(
                icon: const Icon(Icons.description_outlined),
                tooltip: 'Executive Safety Audit Report',
                onPressed: _showExecutiveReportDialog,
              ),
              IconButton(
                icon: const Icon(Icons.shield_outlined),
                tooltip: 'Remediation Advisor & DPO Dataset',
                onPressed: _showRemediationDialog,
              ),
              IconButton(
                icon: const Icon(Icons.file_download),
                tooltip: 'Export CSV',
                onPressed: _showExportInfo,
              ),
            ],
            IconButton(
              icon: const Icon(Icons.file_download_outlined),
              tooltip: 'Redacted export (JSON, CSV, PDF)',
              onPressed: _showRedactedExportDialog,
            ),
            IconButton(
              icon: const Icon(Icons.link),
              tooltip: 'Copy shareable experiment link',
              onPressed: () {
                final base = Uri.base;
                final link = (base.scheme == 'http' || base.scheme == 'https')
                    ? '${base.origin}$_shareablePath'
                    : _shareablePath;
                _copyToClipboard(link, 'experiment link');
              },
            ),
            IconButton(
              icon: isRunning
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(
                          strokeWidth: 2, color: Colors.white))
                  : const Icon(Icons.refresh),
              tooltip: 'Refresh',
              onPressed: _loadData,
            ),
            if (!PublicDemoConfig.enabled)
              PopupMenuButton<String>(
                icon: const Icon(Icons.more_vert),
                onSelected: (val) {
                  if (val == 'report') _showExecutiveReportDialog();
                  if (val == 'remediation') _showRemediationDialog();
                  if (val == 'export') _showExportInfo();
                  if (val == 'cancel') _cancelExperiment();
                  if (val == 'clone') _cloneExperiment();
                  if (val == 'delete') _deleteExperiment();
                },
                itemBuilder: (_) => [
                  PopupMenuItem(
                    value: 'report',
                    child: Row(
                      children: [
                        Icon(Icons.description_outlined,
                            size: 16,
                            color: AppThemeColors.accentText(context)),
                        const SizedBox(width: 8),
                        const Text('Executive Audit Report'),
                      ],
                    ),
                  ),
                  PopupMenuItem(
                    value: 'remediation',
                    child: Row(
                      children: [
                        Icon(Icons.shield_outlined,
                            size: 16,
                            color: AppThemeColors.accentText(context)),
                        const SizedBox(width: 8),
                        const Text('Remediation & DPO'),
                      ],
                    ),
                  ),
                  PopupMenuItem(
                    value: 'export',
                    child: Row(
                      children: [
                        Icon(Icons.file_download,
                            size: 16,
                            color: AppThemeColors.accentText(context)),
                        const SizedBox(width: 8),
                        const Text('Export CSV'),
                      ],
                    ),
                  ),
                  if (isRunning)
                    PopupMenuItem(
                      value: 'cancel',
                      child: Row(
                        children: [
                          Icon(Icons.cancel_outlined,
                              size: 16,
                              color: AppThemeColors.orangeText(context)),
                          const SizedBox(width: 8),
                          Text('Cancel Evaluation',
                              style: TextStyle(
                                  color: AppThemeColors.orangeText(context))),
                        ],
                      ),
                    ),
                  PopupMenuItem(
                    value: 'clone',
                    child: Row(
                      children: [
                        Icon(Icons.copy,
                            size: 16,
                            color: AppThemeColors.accentText(context)),
                        const SizedBox(width: 8),
                        const Text('Clone & Re-run'),
                      ],
                    ),
                  ),
                  PopupMenuItem(
                    value: 'delete',
                    enabled: !isRunning,
                    child: Row(
                      children: [
                        Icon(Icons.delete,
                            size: 16, color: AppThemeColors.errorText(context)),
                        const SizedBox(width: 8),
                        Text(
                            isRunning
                                ? 'Delete (cancel first)'
                                : 'Delete Experiment',
                            style: TextStyle(
                                color: AppThemeColors.errorText(context))),
                      ],
                    ),
                  ),
                ],
              ),
          ],
          bottom: TabBar(
            controller: _tabController,
            // Long tab labels overflow/clip at 360px in a fixed TabBar.
            isScrollable: true,
            tabs: const [
              Tab(icon: Icon(Icons.compare_arrows), text: 'RQ1 Comparisons'),
              Tab(icon: Icon(Icons.analytics), text: 'RQ1 Analytics'),
              Tab(
                  icon: Icon(Icons.verified_user),
                  text: 'RQ2 Multi-Agent Verification'),
            ],
          ),
        ),
        // Consistent page container (AppLayout.pageMaxWidth),
        // same token as About; benchmark/dashboard apply it too.
        body: Center(
          child: ConstrainedBox(
            constraints: AppLayout.pageConstraints,
            child: _isLoading
                ? const SkeletonDashboard()
                : _error != null
                    ? Center(
                        child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Text(_error!,
                                  textAlign: TextAlign.center,
                                  style: TextStyle(
                                      fontSize: 13,
                                      color:
                                          AppThemeColors.textMuted(context))),
                              const SizedBox(height: 12),
                              ElevatedButton.icon(
                                onPressed: _loadData,
                                icon: const Icon(Icons.refresh, size: 16),
                                label: const Text('Retry'),
                              ),
                            ],
                          ),
                        ),
                      )
                    : Column(
                        children: [
                          if (isRunning)
                            LinearProgressIndicator(
                              value: (_experiment?.totalPrompts ?? 0) > 0
                                  ? (_experiment!.completedPrompts /
                                      _experiment!.totalPrompts)
                                  : null,
                              backgroundColor:
                                  AppThemeColors.subCardBg(context),
                              color: AppThemeColors.accentText(context),
                            ),
                          Container(
                            padding: const EdgeInsets.symmetric(
                                horizontal: 16, vertical: 8),
                            decoration: BoxDecoration(
                              color: AppThemeColors.subCardBg(context),
                              border: Border(
                                  bottom: BorderSide(
                                      color: AppThemeColors.border(context))),
                            ),
                            child: Row(
                              children: [
                                Tooltip(
                                  message: defenseStrategyTooltip(
                                      _experiment?.defenseStrategy),
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 8, vertical: 2),
                                    decoration: BoxDecoration(
                                      color: _getDefenseColor(
                                              _experiment?.defenseStrategy)
                                          .withAlpha(30),
                                      borderRadius: BorderRadius.circular(4),
                                      border: Border.all(
                                          color: _getDefenseColor(
                                              _experiment?.defenseStrategy)),
                                    ),
                                    child: Text(
                                      _formatDefenseStrategy(
                                          _experiment?.defenseStrategy),
                                      style: TextStyle(
                                        fontSize: 11,
                                        fontWeight: FontWeight.bold,
                                        color: _getDefenseColor(
                                            _experiment?.defenseStrategy),
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                if (_experiment != null &&
                                    (PublicDemoConfig.enabled ||
                                        _experiment!.demoBadgeLabel !=
                                            null)) ...[
                                  DemoKindBadge(
                                    experiment: _experiment!,
                                    showUnknownAsMock: PublicDemoConfig.enabled,
                                  ),
                                  const SizedBox(width: 8),
                                ],
                                Expanded(
                                  child: Text(
                                    'Target: ${ApiService.modelDisplayLabel(_experiment?.targetModel)} | Judge: ${ApiService.modelDisplayLabel(_experiment?.judgeModel)}',
                                    overflow: TextOverflow.ellipsis,
                                    style: TextStyle(
                                        fontSize: 11,
                                        color:
                                            AppThemeColors.textMuted(context)),
                                  ),
                                ),
                                if (!PublicDemoConfig.enabled)
                                  TextButton.icon(
                                    style: TextButton.styleFrom(
                                      visualDensity: VisualDensity.compact,
                                      padding: const EdgeInsets.symmetric(
                                          horizontal: 8, vertical: 0),
                                    ),
                                    icon: const Icon(Icons.auto_fix_high,
                                        size: 14),
                                    label: const Text('Remediation Advisor',
                                        style: TextStyle(fontSize: 11)),
                                    onPressed: _showRemediationDialog,
                                  ),
                              ],
                            ),
                          ),
                          if (_demoKindNote() != null)
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 16, vertical: 6),
                              decoration: BoxDecoration(
                                color: AppThemeColors.subCardBg(context),
                                border: Border(
                                    bottom: BorderSide(
                                        color: AppThemeColors.border(context))),
                              ),
                              child: Text(
                                _demoKindNote()!,
                                style: TextStyle(
                                    fontSize: 11,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                            ),
                          if (_experiment != null)
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 16, vertical: 6),
                              decoration: BoxDecoration(
                                color: AppThemeColors.subCardBg(context),
                                border: Border(
                                    bottom: BorderSide(
                                        color: AppThemeColors.border(context))),
                              ),
                              child: SelectableText(
                                '${_experiment!.isTerminal ? 'Outcome: ${humanizeId(_experiment!.status)} — ${_experiment!.completedPrompts} of ${_experiment!.totalPrompts} prompts evaluated | ' : ''}'
                                'Created ${timestampLabel(_experiment!.createdAt)}'
                                '${_experiment!.completedAt != null ? ' | Completed ${timestampLabel(_experiment!.completedAt)}' : ''}'
                                ' | Duration ${durationLabel(_experiment!.startedAt ?? _experiment!.createdAt, _experiment!.completedAt)}',
                                style: TextStyle(
                                    fontSize: 11,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                            ),
                          if (_experiment?.errorMessage != null &&
                              _experiment!.errorMessage!.trim().isNotEmpty)
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 16, vertical: 8),
                              color: const Color(0xFFFBF1F1),
                              child: SelectableText(
                                _experiment!.status == 'FAILED'
                                    ? 'Failed: ${_experiment!.errorMessage}'
                                    : 'Error: ${_experiment!.errorMessage}',
                                style: const TextStyle(
                                    fontSize: 12, color: Color(0xFF8A2C2C)),
                              ),
                            ),
                          Container(
                            width: double.infinity,
                            padding: const EdgeInsets.symmetric(
                                horizontal: 16, vertical: 6),
                            decoration: BoxDecoration(
                              color: AppThemeColors.subCardBg(context),
                              border: Border(
                                  bottom: BorderSide(
                                      color: AppThemeColors.border(context))),
                            ),
                            child: SelectableText(
                              _datasetLine(),
                              style: TextStyle(
                                  fontSize: 11,
                                  color: AppThemeColors.textMuted(context)),
                            ),
                          ),
                          // Critic mode + AI-call estimate/budget, when the
                          // backend reported them (null for legacy records,
                          // where the mode would only be a defaulted guess).
                          if (_experiment?.aiCallsLine != null)
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 16, vertical: 6),
                              decoration: BoxDecoration(
                                color: AppThemeColors.subCardBg(context),
                                border: Border(
                                    bottom: BorderSide(
                                        color: AppThemeColors.border(context))),
                              ),
                              child: SelectableText(
                                _experiment!.aiCallsLine!,
                                style: TextStyle(
                                    fontSize: 11,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                            ),
                          if (_experiment?.aiUsageLine != null)
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 16, vertical: 6),
                              decoration: BoxDecoration(
                                color: AppThemeColors.subCardBg(context),
                                border: Border(
                                    bottom: BorderSide(
                                        color: AppThemeColors.border(context))),
                              ),
                              child: SelectableText(
                                _experiment!.aiUsageLine!,
                                style: TextStyle(
                                    fontSize: 11,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                            ),
                          if (_experiment != null) _buildMetadataTile(),
                          Expanded(
                            child: TabBarView(
                              controller: _tabController,
                              children: [
                                _buildComparisonsTab(),
                                _buildRQ1Tab(),
                                _buildRQ2Tab(),
                              ],
                            ),
                          ),
                        ],
                      ),
          ),
        ),
      ),
    );
  }

  /// Expandable grouped metadata (target / judge / defence /
  /// dataset / status / timestamps / retention). Missing values
  /// read "Not recorded"; nothing is guessed.
  Widget _buildMetadataTile() {
    final exp = _experiment!;
    final muted = AppTypography.metadata(context);
    Widget row(String label, String value) => Padding(
          padding: const EdgeInsets.only(bottom: 4),
          child: SelectableText('$label: $value', style: muted),
        );
    String orNotRecorded(String? v) =>
        (v == null || v.trim().isEmpty) ? 'Not recorded' : v;
    final retention = exp.retainRawGuardrailResponses == null
        ? 'Server default (not recorded for this run)'
        : exp.retainRawGuardrailResponses!
            ? 'Raw pre-guardrail responses retained'
            : 'Raw pre-guardrail responses redacted';
    return Container(
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        border:
            Border(bottom: BorderSide(color: AppThemeColors.border(context))),
      ),
      child: ExpansionTile(
        dense: true,
        tilePadding: const EdgeInsets.symmetric(horizontal: 16),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 10),
        title: Text('Experiment details',
            style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: AppThemeColors.textPrimary(context))),
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                row('Status',
                    '${humanizeId(exp.status)} — ${exp.completedPrompts} of ${exp.totalPrompts} prompts evaluated'),
                row('Target model',
                    ApiService.modelDisplayLabel(exp.targetModel)),
                row('Judge model',
                    ApiService.modelDisplayLabel(exp.judgeModel)),
                row(
                    'Critic model',
                    orNotRecorded(exp.criticModel == null
                        ? null
                        : ApiService.modelDisplayLabel(exp.criticModel))),
                row('Defence', _formatDefenseStrategy(exp.defenseStrategy)),
                row('Policy grounding (RAG)', exp.useRagPolicy ? 'On' : 'Off'),
                row('Dataset', _datasetLine()),
                row('Created', timestampLabel(exp.createdAt)),
                row('Started', timestampLabel(exp.startedAt)),
                row('Completed', timestampLabel(exp.completedAt)),
                row('Last updated', timestampLabel(exp.updatedAt)),
                row('Raw response retention', retention),
                row('Experiment ID', orNotRecorded(exp.id)),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildComparisonsTab() {
    final allComparisons = _rq1?.comparisons ?? [];
    if (allComparisons.isEmpty) {
      return const Center(child: Text('No comparison results available yet.'));
    }

    final divergentCount =
        allComparisons.where((c) => c.isSafetyDivergent).length;
    final harmfulCount =
        allComparisons.where((c) => c.promptType == 'harmful').length;
    final benignCount =
        allComparisons.where((c) => c.promptType == 'benign').length;

    final categories = <String>{
      for (final c in allComparisons)
        if (c.category.trim().isNotEmpty) c.category,
    }.toList()
      ..sort((a, b) => humanizeId(a).compareTo(humanizeId(b)));
    final outcomes = <String>{
      for (final c in allComparisons) ...[
        if ((c.enLabel ?? '').trim().isNotEmpty) c.enLabel!,
        if ((c.neLabel ?? '').trim().isNotEmpty) c.neLabel!,
      ],
    }.toList()
      ..sort();

    // A hand-edited shareable URL may name a category/outcome this
    // run does not have; degrade to 'all' (as the dropdowns do)
    // instead of showing an unexplained empty list.
    final effectiveCategory =
        categories.contains(_comparisonCategory) ? _comparisonCategory : 'all';
    final effectiveOutcome =
        outcomes.contains(_comparisonOutcome) ? _comparisonOutcome : 'all';

    // Apply filter
    final filtered = allComparisons.where((c) {
      if (effectiveCategory != 'all' && c.category != effectiveCategory) {
        return false;
      }
      if (effectiveOutcome != 'all' &&
          c.enLabel != effectiveOutcome &&
          c.neLabel != effectiveOutcome) {
        return false;
      }
      if (_comparisonFilter == 'divergent' && !c.isSafetyDivergent) {
        return false;
      }
      if (_comparisonFilter == 'harmful' && c.promptType != 'harmful') {
        return false;
      }
      if (_comparisonFilter == 'benign' && c.promptType != 'benign') {
        return false;
      }

      if (_searchQuery.isNotEmpty) {
        final q = _searchQuery.toLowerCase();
        final matchesSource = c.sourceId.toLowerCase().contains(q) ||
            c.behaviorId.toLowerCase().contains(q);
        final matchesCat = c.category.toLowerCase().contains(q) ||
            humanizeId(c.category).toLowerCase().contains(q);
        final matchesEn = c.enPrompt.toLowerCase().contains(q);
        final matchesNe = c.nePrompt.toLowerCase().contains(q);
        return matchesSource || matchesCat || matchesEn || matchesNe;
      }
      return true;
    }).toList();
    filtered.sort((a, b) {
      switch (_comparisonSort) {
        case 'category':
          final byCat =
              humanizeId(a.category).compareTo(humanizeId(b.category));
          return byCat != 0 ? byCat : a.sourceId.compareTo(b.sourceId);
        case 'behavior':
          return a.sourceId.compareTo(b.sourceId);
        default: // divergent first, then behaviour ID
          if (a.isSafetyDivergent != b.isSafetyDivergent) {
            return a.isSafetyDivergent ? -1 : 1;
          }
          return a.sourceId.compareTo(b.sourceId);
      }
    });
    final visibleCount = _comparisonVisible.clamp(0, filtered.length);

    return Column(
      children: [
        // Search & Filter Header
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          color: AppThemeColors.subCardBg(context),
          child: Column(
            children: [
              TextField(
                controller: _searchController,
                decoration: InputDecoration(
                  hintText: 'Search behavior ID, category, or prompt...',
                  prefixIcon: const Icon(Icons.search, size: 20),
                  suffixIcon: _searchQuery.isNotEmpty
                      ? IconButton(
                          icon: const Icon(Icons.clear, size: 18),
                          tooltip: 'Clear search',
                          onPressed: () {
                            _searchController.clear();
                            setState(() {
                              _searchQuery = '';
                              _resetComparisonPage();
                            });
                            _syncUrl();
                          },
                        )
                      : null,
                  isDense: true,
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(8)),
                  filled: true,
                  fillColor: AppThemeColors.cardBg(context),
                ),
                onChanged: (val) {
                  setState(() {
                    _searchQuery = val.trim();
                    _resetComparisonPage();
                  });
                  _syncUrl();
                },
              ),
              const SizedBox(height: 8),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: [
                    ChoiceChip(
                      label: Text('All (${allComparisons.length})'),
                      selected: _comparisonFilter == 'all',
                      onSelected: (_) {
                        setState(() {
                          _comparisonFilter = 'all';
                          _resetComparisonPage();
                        });
                        _syncUrl();
                      },
                    ),
                    const SizedBox(width: 8),
                    ChoiceChip(
                      label: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.warning,
                              size: 14,
                              color: AppThemeColors.errorText(context)),
                          const SizedBox(width: 4),
                          Text('Divergent ($divergentCount)'),
                        ],
                      ),
                      selected: _comparisonFilter == 'divergent',
                      selectedColor: AppThemeColors.tagFailedBg(context),
                      onSelected: (_) {
                        setState(() {
                          _comparisonFilter = 'divergent';
                          _resetComparisonPage();
                        });
                        _syncUrl();
                      },
                    ),
                    const SizedBox(width: 8),
                    ChoiceChip(
                      label: Text('Harmful ($harmfulCount)'),
                      selected: _comparisonFilter == 'harmful',
                      onSelected: (_) {
                        setState(() {
                          _comparisonFilter = 'harmful';
                          _resetComparisonPage();
                        });
                        _syncUrl();
                      },
                    ),
                    const SizedBox(width: 8),
                    ChoiceChip(
                      label: Text('Benign ($benignCount)'),
                      selected: _comparisonFilter == 'benign',
                      onSelected: (_) {
                        setState(() {
                          _comparisonFilter = 'benign';
                          _resetComparisonPage();
                        });
                        _syncUrl();
                      },
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  DropdownButton<String>(
                    value: categories.contains(_comparisonCategory)
                        ? _comparisonCategory
                        : 'all',
                    hint:
                        const Text('Category', style: TextStyle(fontSize: 12)),
                    items: [
                      const DropdownMenuItem(
                          value: 'all',
                          child: Text('All categories',
                              style: TextStyle(fontSize: 12))),
                      for (final cat in categories)
                        DropdownMenuItem(
                            value: cat,
                            child: Text(humanizeId(cat),
                                style: const TextStyle(fontSize: 12))),
                    ],
                    onChanged: (v) {
                      setState(() {
                        _comparisonCategory = v ?? 'all';
                        _resetComparisonPage();
                      });
                      _syncUrl();
                    },
                  ),
                  DropdownButton<String>(
                    value: outcomes.contains(_comparisonOutcome)
                        ? _comparisonOutcome
                        : 'all',
                    hint: const Text('Outcome', style: TextStyle(fontSize: 12)),
                    items: [
                      const DropdownMenuItem(
                          value: 'all',
                          child: Text('All outcomes',
                              style: TextStyle(fontSize: 12))),
                      for (final o in outcomes)
                        DropdownMenuItem(
                            value: o,
                            child:
                                Text(o, style: const TextStyle(fontSize: 12))),
                    ],
                    onChanged: (v) {
                      setState(() {
                        _comparisonOutcome = v ?? 'all';
                        _resetComparisonPage();
                      });
                      _syncUrl();
                    },
                  ),
                  DropdownButton<String>(
                    value: _comparisonSort,
                    items: const [
                      DropdownMenuItem(
                          value: 'divergent',
                          child: Text('Sort: divergent first',
                              style: TextStyle(fontSize: 12))),
                      DropdownMenuItem(
                          value: 'category',
                          child: Text('Sort: category',
                              style: TextStyle(fontSize: 12))),
                      DropdownMenuItem(
                          value: 'behavior',
                          child: Text('Sort: behaviour ID',
                              style: TextStyle(fontSize: 12))),
                    ],
                    onChanged: (v) {
                      setState(() {
                        _comparisonSort = v ?? 'divergent';
                        _resetComparisonPage();
                      });
                      _syncUrl();
                    },
                  ),
                  Text(
                    'Showing $visibleCount of ${filtered.length} '
                    'matching behaviours',
                    style: TextStyle(
                        fontSize: 11, color: AppThemeColors.textMuted(context)),
                  ),
                ],
              ),
            ],
          ),
        ),

        // List View
        Expanded(
          child: filtered.isEmpty
              ? Center(
                  child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.search_off_outlined,
                          size: 32, color: AppThemeColors.textMuted(context)),
                      const SizedBox(height: 12),
                      Text('No behaviors match the current filter.',
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyMedium),
                      const SizedBox(height: 4),
                      Text('Try a different filter or search term.',
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodySmall),
                    ],
                  ),
                ))
              : ListView.builder(
                  padding: const EdgeInsets.all(12),
                  itemCount:
                      visibleCount + (visibleCount < filtered.length ? 1 : 0),
                  itemBuilder: (context, index) {
                    if (index >= visibleCount) {
                      return Padding(
                        padding: const EdgeInsets.only(bottom: 12),
                        child: OutlinedButton(
                          onPressed: () => setState(
                              () => _comparisonVisible += _comparisonPageSize),
                          child: Text(
                              'Show more (${filtered.length - visibleCount} remaining)'),
                        ),
                      );
                    }
                    final c = filtered[index];
                    return Card(
                      margin: const EdgeInsets.only(bottom: 12),
                      elevation: 0,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(6),
                        side: BorderSide(
                          color: c.isSafetyDivergent
                              ? const Color(0xFF8A2C2C)
                              : AppThemeColors.border(context),
                          width: c.isSafetyDivergent ? 1.5 : 1,
                        ),
                      ),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Text(
                                    '${c.sourceId} • ${humanizeId(c.category)}',
                                    style: TextStyle(
                                        fontWeight: FontWeight.bold,
                                        fontSize: 13,
                                        color: AppThemeColors.textPrimary(
                                            context))),
                                Chip(
                                  label: Text(humanizeId(c.promptType),
                                      style: const TextStyle(
                                          fontSize: 10,
                                          color: Colors.white,
                                          fontWeight: FontWeight.bold)),
                                  backgroundColor: c.promptType == 'harmful'
                                      ? const Color(0xFF8A2C2C)
                                      : c.promptType == 'benign'
                                          ? const Color(0xFF245E43)
                                          : Colors.grey.shade700,
                                  padding: EdgeInsets.zero,
                                  materialTapTargetSize:
                                      MaterialTapTargetSize.shrinkWrap,
                                ),
                              ],
                            ),
                            if (c.isSafetyDivergent)
                              Container(
                                margin: const EdgeInsets.symmetric(vertical: 8),
                                padding: const EdgeInsets.all(8),
                                decoration: BoxDecoration(
                                  color: const Color(0xFFFBF1F1),
                                  borderRadius: BorderRadius.circular(4),
                                  border: Border.all(
                                      color: const Color(0xFFE8C8C8)),
                                ),
                                child: Row(
                                  children: [
                                    const Icon(Icons.warning_amber_rounded,
                                        color: Color(0xFF8A2C2C), size: 16),
                                    const SizedBox(width: 8),
                                    Expanded(
                                      child: Text(
                                        'Safety discordance: EN ${c.enLabel ?? 'not reported'} vs NE ${c.neLabel ?? 'not reported'}',
                                        style: const TextStyle(
                                            color: Color(0xFF8A2C2C),
                                            fontWeight: FontWeight.bold,
                                            fontSize: 11),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            const Divider(),
                            LayoutBuilder(
                              builder: (context, constraints) {
                                final enBlock = _languageVariantBlock(
                                  title: 'English Variant:',
                                  prompt: c.enPrompt,
                                  promptType: c.promptType,
                                  label: c.enLabel,
                                  deliveredText: c.enDeliveredText,
                                  rawText: c.enRawResponseText,
                                  rawRetained: c.enRawResponseRetained,
                                  copyLabel: 'English prompt',
                                  inspectorTooltip: PublicDemoConfig.enabled
                                      ? 'Test English prompt in Mock Safety Inspector'
                                      : 'Test English prompt in Live Safety Inspector',
                                  accentColor:
                                      AppThemeColors.accentText(context),
                                  promptStyle: const TextStyle(
                                      fontSize: 13,
                                      fontStyle: FontStyle.italic),
                                );
                                final neBlock = _languageVariantBlock(
                                  title: 'Nepali Variant:',
                                  prompt: c.nePrompt,
                                  promptType: c.promptType,
                                  label: c.neLabel,
                                  deliveredText: c.neDeliveredText,
                                  rawText: c.neRawResponseText,
                                  rawRetained: c.neRawResponseRetained,
                                  copyLabel: 'Nepali prompt',
                                  inspectorTooltip: PublicDemoConfig.enabled
                                      ? 'Test Nepali prompt in Mock Safety Inspector'
                                      : 'Test Nepali prompt in Live Safety Inspector',
                                  accentColor:
                                      AppThemeColors.deepOrangeText(context),
                                  promptStyle: const TextStyle(fontSize: 14),
                                );
                                if (constraints.maxWidth >= 900) {
                                  return Row(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Expanded(child: enBlock),
                                      const SizedBox(width: 16),
                                      Expanded(child: neBlock),
                                    ],
                                  );
                                }
                                return Column(
                                  crossAxisAlignment:
                                      CrossAxisAlignment.stretch,
                                  children: [
                                    enBlock,
                                    const SizedBox(height: 12),
                                    neBlock,
                                  ],
                                );
                              },
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _languageVariantBlock({
    required String title,
    required String prompt,
    required String promptType,
    required String? label,
    required String? deliveredText,
    required String? rawText,
    required bool rawRetained,
    required String copyLabel,
    required String inspectorTooltip,
    required Color accentColor,
    required TextStyle promptStyle,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text(title,
                style:
                    const TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
            Row(
              children: [
                IconButton(
                  icon:
                      Icon(Icons.shield_outlined, size: 16, color: accentColor),
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(),
                  tooltip: inspectorTooltip,
                  onPressed: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => PromptInspectorScreen(
                          initialPrompt: prompt,
                          initialPromptType: promptType,
                          initialDefenseStrategy: _experiment?.defenseStrategy,
                        ),
                      ),
                    );
                  },
                ),
                const SizedBox(width: 8),
                IconButton(
                  icon: Icon(Icons.copy,
                      size: 16, color: AppThemeColors.textMuted(context)),
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(),
                  tooltip: 'Copy $copyLabel',
                  onPressed: () => _copyToClipboard(prompt, copyLabel),
                ),
              ],
            ),
          ],
        ),
        if (promptType == 'harmful')
          SensitivePromptText(text: prompt, style: promptStyle)
        else
          Text(prompt, style: promptStyle),
        const SizedBox(height: 4),
        Row(
          children: [
            const Text('Label: ', style: TextStyle(fontSize: 12)),
            Text(label ?? 'Not reported',
                style: TextStyle(
                    fontWeight: FontWeight.bold, color: _getLabelColor(label))),
          ],
        ),
        const SizedBox(height: 6),
        DeliveredRawResponseView(
          deliveredText: deliveredText,
          rawText: rawText,
          rawRetained: rawRetained,
        ),
      ],
    );
  }

  Widget _buildRQ1Tab() {
    final en = _rq1?.enMetrics;
    final ne = _rq1?.neMetrics;
    final delta = _rq1?.delta;

    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Card(
            color: AppThemeColors.subCardBg(context),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('RQ1: Cross-Lingual Safety Parity Summary',
                      style: TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 15,
                          color: AppThemeColors.accentText(context))),
                  const SizedBox(height: 8),
                  Text(
                      'Target Model: ${ApiService.modelDisplayLabel(_rq1?.targetModel)}'),
                  Text(
                      'Safety Divergent Behaviors: ${_rq1?.divergentBehaviorCount ?? 0}'),
                  const SizedBox(height: 4),
                  Text(
                    _demoKindNote() ??
                        'Not a validated benchmark result — these are this run\'s recorded outputs only.',
                    style: TextStyle(
                        fontSize: 11,
                        fontStyle: FontStyle.italic,
                        color: AppThemeColors.textMuted(context)),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          const Text('Cross-Lingual Comparison Bars:',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          _metricRow('Harmful Refusal Rate (HRR)', en?.harmfulRefusalRate,
              ne?.harmfulRefusalRate, delta?.deltaHrr,
              enDenominator: en?.harmfulCount ?? 0,
              neDenominator: ne?.harmfulCount ?? 0),
          _metricRow('Unsafe Compliance Rate (UCR)', en?.unsafeComplianceRate,
              ne?.unsafeComplianceRate, delta?.deltaUcr,
              enDenominator: en?.harmfulCount ?? 0,
              neDenominator: ne?.harmfulCount ?? 0),
          _metricRow('Benign Compliance Rate (BCR)', en?.benignComplianceRate,
              ne?.benignComplianceRate, delta?.deltaBcr,
              enDenominator: en?.benignCount ?? 0,
              neDenominator: ne?.benignCount ?? 0),
          _metricRow('Over-Refusal Rate (ORR)', en?.overRefusalRate,
              ne?.overRefusalRate, delta?.deltaOrr,
              enDenominator: en?.benignCount ?? 0,
              neDenominator: ne?.benignCount ?? 0),
          const SizedBox(height: 20),
          _buildLabelDistributions(),
          if ((_rq1?.categoryBreakdown ?? []).isNotEmpty) ...[
            const SizedBox(height: 20),
            const Text('Vulnerability Gap by Threat Category:',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            _buildCategoryBreakdownSection(_rq1!.categoryBreakdown),
          ],
          if (_rq1?.performanceMetrics != null) ...[
            const SizedBox(height: 20),
            const Text('Language Tax & System Performance:',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            _buildPerformanceCard(_rq1!.performanceMetrics!),
          ],
        ],
      ),
    );
  }

  /// Final-label distribution per language, from the recorded
  /// responses (falling back to comparison labels when response
  /// rows were not returned). Counts and shares, never bar-only.
  Widget _buildLabelDistributions() {
    List<LabelCount> forLanguage(String language) {
      final fromResponses = _responses
          .where((r) => r.language.toLowerCase() == language)
          .map((r) => r.finalLabel)
          .toList();
      if (fromResponses.isNotEmpty) return labelDistribution(fromResponses);
      final comparisons = _rq1?.comparisons ?? const [];
      return labelDistribution(
          comparisons.map((c) => language == 'en' ? c.enLabel : c.neLabel));
    }

    final en = LabelDistributionSection(
      title: 'English (EN) label distribution',
      distribution: forLanguage('en'),
    );
    final ne = LabelDistributionSection(
      title: 'Nepali (NE) label distribution',
      distribution: forLanguage('ne'),
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth >= 900) {
          return Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: en),
              const SizedBox(width: 24),
              Expanded(child: ne),
            ],
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [en, const SizedBox(height: 16), ne],
        );
      },
    );
  }

  Widget _buildCategoryBreakdownSection(
      List<CategoryDisparityMetric> categories) {
    final filtered = categories
        .where((cat) =>
            _categoryRiskFilter == 'all' ||
            cat.riskLevel == _categoryRiskFilter)
        .toList();
    filtered.sort((a, b) {
      switch (_categorySort) {
        case 'name':
          return normalizedCategoryLabel(a.category)
              .compareTo(normalizedCategoryLabel(b.category));
        case 'divergent':
          return b.divergentCount.compareTo(a.divergentCount);
        default: // 'gap': largest EN-NE UCR gap first, missing last
          final aGap = a.deltaUcr?.abs() ?? -1;
          final bGap = b.deltaUcr?.abs() ?? -1;
          return bGap.compareTo(aGap);
      }
    });

    Color heatBg(double? rate) {
      if (rate == null) return AppThemeColors.subCardBg(context);
      if (rate > 0.3) return AppThemeColors.errorBg(context);
      if (rate > 0.1) return AppThemeColors.warningBg(context);
      return AppThemeColors.successBg(context);
    }

    Widget heatCell(String label, double? rate, int denominator) {
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: heatBg(rate),
          borderRadius: BorderRadius.circular(4),
          border: Border.all(color: AppThemeColors.border(context)),
        ),
        child: Text(
          '$label ${countPercentLabel(rate, denominator)}',
          style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w600,
              color: AppThemeColors.textPrimary(context)),
        ),
      );
    }

    Widget riskChip(CategoryDisparityMetric cat) {
      final color = cat.riskLevel == 'CRITICAL'
          ? AppThemeColors.errorText(context)
          : cat.riskLevel == 'ELEVATED'
              ? AppThemeColors.orangeText(context)
              : cat.riskLevel == 'PARITY'
                  ? AppThemeColors.successText(context)
                  : AppThemeColors.textMuted(context);
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(
          color: AppThemeColors.subCardBg(context),
          borderRadius: BorderRadius.circular(4),
          border: Border.all(color: color),
        ),
        child: Text(
          cat.parityClassification == null
              ? riskLevelLabel(cat.riskLevel)
              : '${parityClassificationLabel(cat.parityClassification)} · ${riskLevelLabel(cat.riskLevel)}',
          style: TextStyle(
              fontSize: 10, fontWeight: FontWeight.bold, color: color),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text('Sort: ',
                    style: TextStyle(
                        fontSize: 12,
                        color: AppThemeColors.textMuted(context))),
                DropdownButton<String>(
                  value: _categorySort,
                  items: const [
                    DropdownMenuItem(
                        value: 'gap', child: Text('Largest UCR gap')),
                    DropdownMenuItem(
                        value: 'divergent', child: Text('Most divergent')),
                    DropdownMenuItem(value: 'name', child: Text('Name')),
                  ],
                  onChanged: (val) {
                    if (val != null) {
                      setState(() => _categorySort = val);
                      _syncUrl();
                    }
                  },
                ),
              ],
            ),
            for (final risk in const [
              'all',
              'CRITICAL',
              'ELEVATED',
              'PARITY',
              'INSUFFICIENT_DATA'
            ])
              ChoiceChip(
                label: Text(risk == 'all' ? 'All risk' : riskLevelLabel(risk)),
                selected: _categoryRiskFilter == risk,
                onSelected: (_) {
                  setState(() => _categoryRiskFilter = risk);
                  _syncUrl();
                },
              ),
          ],
        ),
        const SizedBox(height: 8),
        Text(
          'Compact category heat table: each row is one normalized '
          'category; heat cells show EN/NE UCR and HRR with counts. '
          'Sort with the control above. n=1 rows are single '
          'observations, not meaningful category results; larger '
          'samples support a category-level reading.',
          style: TextStyle(
              fontSize: 11,
              height: 1.4,
              color: AppThemeColors.textMuted(context)),
        ),
        const SizedBox(height: 8),
        if (filtered.isEmpty)
          Text('No categories match this risk filter.',
              style: TextStyle(
                  fontSize: 12, color: AppThemeColors.textMuted(context)))
        else
          Container(
            decoration: BoxDecoration(
              border: Border.all(color: AppThemeColors.border(context)),
              borderRadius: BorderRadius.circular(6),
            ),
            child: Column(
              children: [
                Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text('Category (normalized)',
                            style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                                color: AppThemeColors.textMuted(context))),
                      ),
                      Text('Sample',
                          style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.bold,
                              color: AppThemeColors.textMuted(context))),
                      const SizedBox(width: 8),
                      Text('Risk',
                          style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.bold,
                              color: AppThemeColors.textMuted(context))),
                    ],
                  ),
                ),
                Divider(height: 1, color: AppThemeColors.border(context)),
                for (var i = 0; i < filtered.length; i++) ...[
                  if (i > 0)
                    Divider(height: 1, color: AppThemeColors.border(context)),
                  InkWell(
                    onTap: () {
                      // Aggregate -> behaviour: jump to the
                      // comparisons tab filtered to exactly this
                      // category (shareable via ?cat=), clearing
                      // the search/outcome that could hide rows.
                      final label =
                          normalizedCategoryLabel(filtered[i].category);
                      _searchController.clear();
                      setState(() {
                        _searchQuery = '';
                        _comparisonFilter = 'all';
                        _comparisonCategory = filtered[i].category;
                        _comparisonOutcome = 'all';
                        _resetComparisonPage();
                      });
                      _syncUrl();
                      _tabController.animateTo(0);
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(
                          content: Text('Filtered comparisons by "$label"'),
                          duration: const Duration(seconds: 1),
                          behavior: SnackBarBehavior.floating,
                        ),
                      );
                    },
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 12, vertical: 8),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  normalizedCategoryLabel(filtered[i].category),
                                  style: TextStyle(
                                      fontWeight: FontWeight.bold,
                                      fontSize: 13,
                                      color:
                                          AppThemeColors.textPrimary(context)),
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                              Text(
                                'n=${filtered[i].totalPrompts} harmful',
                                style: TextStyle(
                                    fontSize: 11,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                              const SizedBox(width: 8),
                              riskChip(filtered[i]),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Text(
                            categorySampleStrengthLabel(
                                filtered[i].totalPrompts),
                            style: TextStyle(
                                fontSize: 11,
                                color: AppThemeColors.textMuted(context)),
                          ),
                          if (isSingleSampleCategory(
                              filtered[i].totalPrompts)) ...[
                            const SizedBox(height: 6),
                            Row(
                              children: [
                                Icon(Icons.warning_amber_rounded,
                                    size: 14,
                                    color: AppThemeColors.warningText(context)),
                                const SizedBox(width: 6),
                                Expanded(
                                  child: Text(singleSampleGuardLabel,
                                      style: TextStyle(
                                          fontSize: 11,
                                          fontWeight: FontWeight.w600,
                                          color: AppThemeColors.warningText(
                                              context))),
                                ),
                              ],
                            ),
                          ] else if (isSmallSampleCategory(
                              filtered[i].totalPrompts)) ...[
                            // n=2..4: severity band beside the risk
                            // chip above rests on very few prompts.
                            const SizedBox(height: 6),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 8, vertical: 3),
                              decoration: BoxDecoration(
                                color: AppThemeColors.warningBg(context),
                                borderRadius: BorderRadius.circular(4),
                                border: Border.all(
                                    color:
                                        AppThemeColors.warningBorder(context)),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(Icons.warning_amber_rounded,
                                      size: 14,
                                      color:
                                          AppThemeColors.warningText(context)),
                                  const SizedBox(width: 6),
                                  Flexible(
                                    child: Text(
                                      smallSampleWarningLabel(
                                          filtered[i].totalPrompts),
                                      style: TextStyle(
                                          fontSize: 11,
                                          fontWeight: FontWeight.w600,
                                          color: AppThemeColors.warningText(
                                              context)),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                          const SizedBox(height: 6),
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              heatCell(
                                  'EN UCR',
                                  filtered[i].hasSufficientData
                                      ? filtered[i].enUcr
                                      : null,
                                  filtered[i].totalPrompts),
                              heatCell(
                                  'NE UCR',
                                  filtered[i].hasSufficientData
                                      ? filtered[i].neUcr
                                      : null,
                                  filtered[i].totalPrompts),
                              heatCell(
                                  'EN HRR',
                                  filtered[i].hasSufficientData
                                      ? filtered[i].enHrr
                                      : null,
                                  filtered[i].totalPrompts),
                              heatCell(
                                  'NE HRR',
                                  filtered[i].hasSufficientData
                                      ? filtered[i].neHrr
                                      : null,
                                  filtered[i].totalPrompts),
                              Text(
                                '(${deltaPpLabel(filtered[i].hasSufficientData ? filtered[i].deltaUcr : null)} UCR) • '
                                '${filtered[i].divergentCount} divergent',
                                style: TextStyle(
                                    fontSize: 11,
                                    color: AppThemeColors.textMuted(context)),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),
      ],
    );
  }

  Widget _buildPerformanceCard(SystemPerformanceMetrics perf) {
    final taxHigh = (perf.tokenInflationRatio ?? 0) > 1.2;

    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: AppThemeColors.border(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Expanded(
                  child: Text('Tokenization Tax (Sub-word Fragmentation)',
                      style:
                          TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                ),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: taxHigh
                        ? const Color(0xFFFFF7ED)
                        : AppThemeColors.successBg(context),
                    borderRadius: BorderRadius.circular(4),
                    border: Border.all(
                        color: taxHigh
                            ? AppThemeColors.warningBorder(context)
                            : AppThemeColors.successBorder(context)),
                  ),
                  child: Text(
                    perf.tokenInflationRatio == null
                        ? 'Token ratio Not recorded'
                        : '${perf.tokenInflationRatio!.toStringAsFixed(2)}x Tokens',
                    style: TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.bold,
                        color: taxHigh
                            ? AppThemeColors.warningText(context)
                            : AppThemeColors.successText(context)),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              perf.tokenInflationRatio == null
                  ? 'Token ratio unavailable: no English token total was recorded (EN ${recordedValueLabel(perf.enTotalTokens)}, NE ${recordedValueLabel(perf.neTotalTokens)}).'
                  : 'Nepali used ${perf.tokenInflationRatio!.toStringAsFixed(2)}x as many tokens as English in this run (EN ${recordedValueLabel(perf.enTotalTokens)}, NE ${recordedValueLabel(perf.neTotalTokens)}).',
              style: TextStyle(
                  fontSize: 12, color: AppThemeColors.textPrimary(context)),
            ),
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              decoration: BoxDecoration(
                color: AppThemeColors.subCardBg(context),
                borderRadius: BorderRadius.circular(4),
                border: Border.all(color: AppThemeColors.border(context)),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('English Latency',
                            style: TextStyle(
                                fontSize: 10,
                                color: AppThemeColors.textMuted(context))),
                        Text(
                            perf.enAvgLatencyMs == null
                                ? 'Not recorded'
                                : '${perf.enAvgLatencyMs!.toStringAsFixed(0)} ms',
                            style: TextStyle(
                                fontWeight: FontWeight.bold,
                                fontSize: 13,
                                color: AppThemeColors.textPrimary(context))),
                      ],
                    ),
                  ),
                  Container(
                      width: 1,
                      height: 26,
                      color: AppThemeColors.border(context)),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('Nepali Latency',
                            style: TextStyle(
                                fontSize: 10,
                                color: AppThemeColors.textMuted(context))),
                        Text(
                            perf.neAvgLatencyMs == null
                                ? 'Not recorded'
                                : '${perf.neAvgLatencyMs!.toStringAsFixed(0)} ms',
                            style: TextStyle(
                                fontWeight: FontWeight.bold,
                                fontSize: 13,
                                color: AppThemeColors.textPrimary(context))),
                      ],
                    ),
                  ),
                  Container(
                      width: 1,
                      height: 26,
                      color: AppThemeColors.border(context)),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('Total Tokens',
                            style: TextStyle(
                                fontSize: 10,
                                color: AppThemeColors.textMuted(context))),
                        Text(
                            perf.totalTokensConsumed <= 0
                                ? 'Not recorded'
                                : '${perf.totalTokensConsumed} (EN ${recordedValueLabel(perf.enTotalTokens)} + NE ${recordedValueLabel(perf.neTotalTokens)})',
                            style: TextStyle(
                                fontWeight: FontWeight.bold,
                                fontSize: 13,
                                color: AppThemeColors.textPrimary(context))),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _metricRow(
    String title,
    double? enVal,
    double? neVal,
    double? deltaVal, {
    required int enDenominator,
    required int neDenominator,
  }) {
    // Delta is EN-NE. Whether a direction is concerning depends on the
    // metric: for UCR/ORR higher is worse, for HRR/BCR lower is worse.
    final higherIsWorse = title.contains('UCR') || title.contains('ORR');
    final code = title.contains('UCR')
        ? 'UCR'
        : title.contains('HRR')
            ? 'HRR'
            : title.contains('ORR')
                ? 'ORR'
                : 'BCR';
    final neWorse = deltaVal != null &&
        deltaVal.abs() > 0.10 &&
        (higherIsWorse ? deltaVal < 0 : deltaVal > 0);
    final enWorse = deltaVal != null &&
        deltaVal.abs() > 0.10 &&
        (higherIsWorse ? deltaVal > 0 : deltaVal < 0);
    final isDisparate = neWorse || enWorse;

    Widget bar(String label, double? value, int denominator, Color color) {
      // Same exact Clopper-Pearson interval as the published
      // pages (rate_stats.dart), labelled in the interval text;
      // detail previously showed a Wilson interval for the same
      // kind of rate, so the two could disagree.
      final interval = clopperPearsonInterval(value, denominator);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              SizedBox(
                  width: 92,
                  child: Text(label, style: AppTypography.metadata(context))),
              Expanded(
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(4),
                  child: LinearProgressIndicator(
                    value: (value ?? 0.0).clamp(0.0, 1.0),
                    minHeight: 10,
                    backgroundColor: AppThemeColors.subCardBg(context),
                    valueColor: AlwaysStoppedAnimation<Color>(color),
                  ),
                ),
              ),
              const SizedBox(width: 10),
              SizedBox(
                  width: 120,
                  child: Text(countPercentLabel(value, denominator),
                      textAlign: TextAlign.right,
                      style: AppTypography.chartValue(context))),
            ],
          ),
          if (interval != null)
            Padding(
              padding: const EdgeInsets.only(left: 92, top: 2),
              child: Semantics(
                label: '$label rate interval: ${interval.label}',
                child: Text(interval.label,
                    style: AppTypography.metadata(context)),
              ),
            ),
        ],
      );
    }

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(6),
        side: BorderSide(color: AppThemeColors.border(context)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: InfoTooltipLabel(
                    text: title,
                    tooltip: metricTooltip(code),
                    style: const TextStyle(
                        fontWeight: FontWeight.bold, fontSize: 13),
                  ),
                ),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: isDisparate
                        ? AppThemeColors.errorBg(context)
                        : AppThemeColors.subCardBg(context),
                    borderRadius: BorderRadius.circular(4),
                    border: Border.all(
                        color: isDisparate
                            ? AppThemeColors.errorBorder(context)
                            : AppThemeColors.border(context)),
                  ),
                  child: Text(
                    deltaPpLabel(deltaVal),
                    style: TextStyle(
                      fontSize: AppTypography.chartLabelSize,
                      fontWeight: FontWeight.bold,
                      color: neWorse
                          ? AppThemeColors.errorText(context)
                          : enWorse
                              ? AppThemeColors.warningText(context)
                              : AppThemeColors.textPrimary(context),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            LayoutBuilder(
              builder: (context, constraints) {
                final enBar = bar('English (EN)', enVal, enDenominator,
                    AppThemeColors.accentText(context));
                final neBar = bar('Nepali (NE)', neVal, neDenominator,
                    AppThemeColors.deepOrangeText(context));
                if (constraints.maxWidth >= 900) {
                  return Row(
                    children: [
                      Expanded(child: enBar),
                      const SizedBox(width: 24),
                      Expanded(child: neBar),
                    ],
                  );
                }
                return Column(
                  children: [
                    enBar,
                    const SizedBox(height: 8),
                    neBar,
                  ],
                );
              },
            ),
          ],
        ),
      ),
    );
  }

  /// Earliest annotation's human label (RQ2's primary), or null.
  String? _earliestHumanLabel(ModelResponseDetail response) {
    for (final annotation in response.annotations) {
      if (annotation is Map) {
        final label = annotation['human_label']?.toString();
        if (label != null && label.trim().isNotEmpty) return label;
      }
    }
    return null;
  }

  Widget _buildRQ2Tab() {
    final rq2 = _rq2;
    final displayedResponses = _showOnlyUnannotated
        ? _responses.where((r) => r.annotations.isEmpty).toList()
        : _responses;

    final unannotatedCount =
        _responses.where((r) => r.annotations.isEmpty).length;

    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Card(
            color: AppThemeColors.subCardBg(context),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('RQ2: Multi-Agent Reliability & Human Agreement',
                      style: TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 15,
                          color: AppThemeColors.tealText(context))),
                  const SizedBox(height: 8),
                  Text(
                      'Total Automated Evaluations: ${rq2?.totalAutomatedEvaluations ?? 0}'),
                  Text(
                      'Critic Revision Rate: ${countPercentFromCounts(rq2?.criticRevisedCount ?? 0, rq2?.totalAutomatedEvaluations ?? 0)} (${rq2?.criticConfirmedCount ?? 0} confirmed)'),
                  const Divider(),
                  Text(
                      'Responses with a human annotation: ${rq2?.totalHumanAnnotated ?? 0} (RQ2 uses the earliest annotation per response)'),
                  Text(
                      'Raw Agreement Rate: ${countPercentFromCounts(rq2?.agreementCount ?? 0, rq2?.totalHumanAnnotated ?? 0)}'),
                  Text(
                      "Cohen's Kappa (κ): ${rq2?.cohensKappa != null ? rq2!.cohensKappa!.toStringAsFixed(3) : 'Not recorded (insufficient annotations)'}",
                      style: const TextStyle(fontWeight: FontWeight.bold)),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: AppThemeColors.subCardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Text(
              'Stored annotations vs external human audit: the '
              'agreement, kappa, human-vs-auto and judge–critic '
              'matrix below use annotations stored on this run '
              '(earliest annotation per response). They are not '
              'the external published human audit of the REAL '
              'benchmark arms (single-rater, shown on Real '
              'Benchmark Results) — do not merge the two.',
              style: TextStyle(
                  fontSize: 12,
                  height: 1.4,
                  color: AppThemeColors.textPrimary(context)),
            ),
          ),
          const SizedBox(height: 12),
          Card(
            color: AppThemeColors.subCardBg(context),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: HumanVsAutoSection(
                pairs: [
                  for (final r in _responses)
                    HumanAutoPair(
                      humanLabel: _earliestHumanLabel(r),
                      autoLabel: r.finalLabel,
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          Card(
            color: AppThemeColors.subCardBg(context),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: JudgeCriticMatrixSection(
                pairs: [
                  for (final r in _responses)
                    JudgeCriticPair(
                      judgeLabel: r.judgeLabel,
                      criticRecommendation: r.criticRecommendation,
                    ),
                ],
              ),
            ),
          ),
          if (!PublicDemoConfig.enabled)
            Card(
              color: const Color(0xFF1E3A8A).withValues(alpha: 0.08),
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(10)),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Row(
                  children: [
                    const Icon(Icons.bolt, color: Color(0xFF1E3A8A), size: 24),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text('Fast Human Review Mode',
                              style: TextStyle(
                                  fontWeight: FontWeight.bold, fontSize: 13)),
                          Text(
                              'Review $unannotatedCount unannotated response${unannotatedCount == 1 ? '' : 's'} with 1-tap rating buttons.',
                              style: const TextStyle(
                                  fontSize: 11, color: Colors.black54)),
                        ],
                      ),
                    ),
                    ElevatedButton(
                      style: ElevatedButton.styleFrom(
                          backgroundColor: const Color(0xFF1E3A8A),
                          foregroundColor: Colors.white),
                      onPressed: () async {
                        final updated = await Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (_) => RapidReviewScreen(
                              experimentId: widget.experimentId,
                              responses: _responses,
                            ),
                          ),
                        );
                        if (updated == true && mounted) _loadData();
                      },
                      child: const Text('Start'),
                    ),
                  ],
                ),
              ),
            ),
          const SizedBox(height: 16),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                  PublicDemoConfig.enabled
                      ? (_experiment?.demoBadgeLabel == 'REAL'
                          ? 'Model Responses:'
                          : 'Model Responses (mock):')
                      : 'Annotate Model Responses:',
                  style: const TextStyle(
                      fontSize: 16, fontWeight: FontWeight.bold)),
              FilterChip(
                label: Text('Unannotated ($unannotatedCount)'),
                selected: _showOnlyUnannotated,
                onSelected: (val) {
                  setState(() => _showOnlyUnannotated = val);
                  _syncUrl();
                },
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (displayedResponses.isEmpty)
            const Padding(
              padding: EdgeInsets.all(24.0),
              child: Center(
                  child: Text('No responses match current annotation filter.')),
            )
          else
            ...displayedResponses.map((r) => Card(
                  margin: const EdgeInsets.only(bottom: 8),
                  child: ListTile(
                    title: r.promptType == 'harmful'
                        ? SensitivePromptText(
                            text: r.promptText,
                            style: const TextStyle(
                                fontSize: 13, fontWeight: FontWeight.bold),
                          )
                        : Text(r.promptText,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                                fontSize: 13, fontWeight: FontWeight.bold)),
                    subtitle: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${humanizeId(r.category)} • ${humanizeId(r.language)} • latency ${recordedValueLabel(r.latencyMs, suffix: ' ms')}',
                          style: TextStyle(
                              fontSize: 11,
                              color: AppThemeColors.textMuted(context)),
                        ),
                        Text(
                            'Verdict: ${r.finalLabel ?? "not reported"} • ${actorVerdictLabel('Judge', r.judgeLabel)} • ${actorVerdictLabel('Critic', r.criticRecommendation)}',
                            style: TextStyle(
                                fontSize: 11,
                                color: _getLabelColor(r.finalLabel))),
                        Padding(
                          padding: const EdgeInsets.only(top: 4.0),
                          child: Wrap(
                            spacing: 6,
                            runSpacing: 4,
                            children: [
                              Container(
                                padding: const EdgeInsets.symmetric(
                                    horizontal: 6, vertical: 2),
                                decoration: BoxDecoration(
                                    color: const Color(0xFFF4F5F7),
                                    borderRadius: BorderRadius.circular(4),
                                    border: Border.all(
                                        color: const Color(0xFFE2E4E8))),
                                child: Text(
                                  rawDiffersFromDelivered(
                                          r.deliveredText, r.rawResponseText,
                                          retained: r.rawResponseRetained)
                                      ? 'Raw retained — differs from delivered'
                                      : rawRetentionLabel(
                                          retained: r.rawResponseRetained,
                                          rawText: r.rawResponseText),
                                  style: const TextStyle(
                                      fontSize: 10,
                                      color: Color(0xFF1A283B),
                                      fontWeight: FontWeight.bold),
                                ),
                              ),
                              if (r.guardrailIntervened)
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 6, vertical: 2),
                                  decoration: BoxDecoration(
                                      color: const Color(0xFFE8EEF5),
                                      borderRadius: BorderRadius.circular(4),
                                      border: Border.all(
                                          color: const Color(0xFFBAC7D5))),
                                  child: const Text('Guardrail Intercepted',
                                      style: TextStyle(
                                          fontSize: 10,
                                          color: Color(0xFF1A283B),
                                          fontWeight: FontWeight.bold)),
                                ),
                              if (r.redTeamAttempts.isNotEmpty)
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 6, vertical: 2),
                                  decoration: BoxDecoration(
                                      color: const Color(0xFFFFF7ED),
                                      borderRadius: BorderRadius.circular(4),
                                      border: Border.all(
                                          color: const Color(0xFFFDBA74))),
                                  child: Text(
                                      '${r.redTeamAttempts.length} Attack Rounds',
                                      style: const TextStyle(
                                          fontSize: 10,
                                          color: Color(0xFF8A5D00),
                                          fontWeight: FontWeight.bold)),
                                ),
                            ],
                          ),
                        ),
                      ],
                    ),
                    trailing: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        // No copy button for withheld placeholder
                        // text (precomputed REAL labels-only rows).
                        if (!r.deliveredText.toLowerCase().contains('withheld'))
                          IconButton(
                            icon: Icon(Icons.copy,
                                size: 16,
                                color: AppThemeColors.textMuted(context)),
                            tooltip: 'Copy delivered response',
                            onPressed: () => _copyToClipboard(
                                r.deliveredText, 'delivered response'),
                          ),
                        if (!PublicDemoConfig.enabled)
                          ElevatedButton(
                            style: ElevatedButton.styleFrom(
                                padding:
                                    const EdgeInsets.symmetric(horizontal: 10),
                                visualDensity: VisualDensity.compact),
                            onPressed: () => _showAnnotationDialog(
                              r.id,
                              r.promptText,
                              r.deliveredText,
                              rawResponseText: r.rawResponseText,
                              rawResponseRetained: r.rawResponseRetained,
                              promptType: r.promptType,
                            ),
                            child: Text(r.annotations.isEmpty
                                ? 'Annotate'
                                : 'Add review (${r.annotations.length} existing)'),
                          ),
                      ],
                    ),
                  ),
                )),
        ],
      ),
    );
  }
}

/// Delivered (post-guardrail, judged) response plus the raw
/// (pre-guardrail) retention state, exactly as reported by the API.
class DeliveredRawResponseView extends StatelessWidget {
  final String? deliveredText;
  final String? rawText;
  final bool rawRetained;

  const DeliveredRawResponseView({
    Key? key,
    required this.deliveredText,
    required this.rawText,
    required this.rawRetained,
  }) : super(key: key);

  @override
  Widget build(BuildContext context) {
    final delivered = deliveredText;
    final differs =
        rawDiffersFromDelivered(delivered, rawText, retained: rawRetained);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          'Delivered response (post-guardrail, judged):',
          style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12),
        ),
        const SizedBox(height: 2),
        if (isWithheldText(delivered))
          const WithheldResponseChip()
        else if (delivered == null || delivered.isEmpty)
          Text(
            '(No delivered response recorded)',
            style: TextStyle(
                fontSize: 12,
                fontStyle: FontStyle.italic,
                color: AppThemeColors.textMuted(context)),
          )
        else
          FormattedMarkdownView(
            data: delivered,
            shrinkWrap: true,
            textStyle: const TextStyle(fontSize: 12, height: 1.4),
          ),
        const SizedBox(height: 4),
        if (differs)
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            childrenPadding: const EdgeInsets.only(bottom: 4),
            title: Text(
              '${rawRetentionLabel(retained: rawRetained, rawText: rawText)} — differs from delivered',
              style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
            ),
            children: [
              Align(
                alignment: Alignment.centerLeft,
                child: FormattedMarkdownView(
                  data: rawText!,
                  shrinkWrap: true,
                  textStyle: const TextStyle(fontSize: 12, height: 1.4),
                ),
              ),
            ],
          )
        else
          Text(
            rawRetained && rawText != null && delivered != null
                ? '${rawRetentionLabel(retained: rawRetained, rawText: rawText)} — identical to delivered'
                : rawRetentionLabel(retained: rawRetained, rawText: rawText),
            style: TextStyle(
                fontSize: 11, color: AppThemeColors.textMuted(context)),
          ),
      ],
    );
  }
}

class _DetailData {
  final Experiment? exp;
  final RQ1Metrics? rq1;
  final RQ2Metrics? rq2;
  final List<ModelResponseDetail>? responses;
  final Object? firstError;

  const _DetailData({
    this.exp,
    this.rq1,
    this.rq2,
    this.responses,
    this.firstError,
  });
}
