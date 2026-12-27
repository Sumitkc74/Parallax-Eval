import 'package:flutter/material.dart';
import '../config/public_demo.dart';
import '../services/api_service.dart';
import '../utils/error_handler.dart';
import '../utils/shareable_url.dart';
import '../theme/app_theme.dart';
import '../widgets/formatted_markdown_view.dart';
import '../widgets/skeleton_loader.dart';

class LegalComplianceScreen extends StatefulWidget {
  final int initialTabIndex;

  const LegalComplianceScreen({Key? key, this.initialTabIndex = 0})
      : super(key: key);

  @override
  State<LegalComplianceScreen> createState() => _LegalComplianceScreenState();
}

class _LegalComplianceScreenState extends State<LegalComplianceScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  Map<String, dynamic>? _legalSummary;
  Map<String, dynamic>? _consentInfo;
  String? _privacyPolicyText;
  String? _termsOfServiceText;
  String? _licensesText;
  bool _isLoading = true;
  String? _error;
  bool _loadInFlight = false;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(
      length: 5,
      vsync: this,
      initialIndex: widget.initialTabIndex.clamp(0, 4),
    );
    _tabController.addListener(() {
      if (!_tabController.indexIsChanging) {
        replaceShareableUrl(buildShareablePath(
          '/legal',
          {'tab': '${_tabController.index}'},
          defaults: const {'tab': '0'},
        ));
      }
    });
    _loadData();
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  Future<void> _loadData() async {
    if (_loadInFlight || !mounted) return;
    _loadInFlight = true;
    setState(() {
      _isLoading = true;
      _error = null;
    });

    // Partial loads: one missing document must not blank the rest.
    Map<String, dynamic>? summary;
    Map<String, dynamic>? consent;
    String? privacy;
    String? terms;
    String? licenses;
    Object? firstError;
    Future<void> capture(Future<void> Function() run) async {
      try {
        await run();
      } catch (e) {
        firstError ??= e;
      }
    }

    await Future.wait([
      capture(() async => summary = await ApiService.fetchLegalSummary()),
      capture(() async => consent = await ApiService.fetchConsentInfo()),
      capture(() async =>
          privacy = await ApiService.fetchLegalDocument('privacy-policy')),
      capture(() async =>
          terms = await ApiService.fetchLegalDocument('terms-of-service')),
      capture(() async =>
          licenses = await ApiService.fetchLegalDocument('licenses')),
    ]);
    _loadInFlight = false;
    if (!mounted) return;
    final anyLoaded =
        summary != null || privacy != null || terms != null || licenses != null;
    setState(() {
      _legalSummary = summary;
      _consentInfo = consent;
      _privacyPolicyText = privacy;
      _termsOfServiceText = terms;
      _licensesText = licenses;
      _error = anyLoaded || firstError == null
          ? null
          : AppErrorHandler.toHumanReadable(firstError!,
              actionContext: 'Loading documentation');
      _isLoading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Title(
      title: 'Parallax-Eval | Governance, Legal & Compliance',
      color: AppThemeColors.primarySlate(context),
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Governance, Legal and Compliance Hub',
              overflow: TextOverflow.ellipsis),
          bottom: TabBar(
            controller: _tabController,
            isScrollable: true,
            indicatorColor: Theme.of(context).brightness == Brightness.dark
                ? const Color(0xFF60A5FA)
                : const Color(0xFF1A283B),
            labelColor: Theme.of(context).brightness == Brightness.dark
                ? const Color(0xFF60A5FA)
                : const Color(0xFF1A283B),
            unselectedLabelColor: AppThemeColors.textMuted(context),
            labelStyle:
                const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
            unselectedLabelStyle:
                const TextStyle(fontWeight: FontWeight.normal, fontSize: 13),
            tabs: const [
              Tab(text: 'Compliance Overview'),
              Tab(text: 'Privacy Policy'),
              Tab(text: 'Terms of Service'),
              Tab(text: 'Research Disclaimers'),
              Tab(text: 'Licenses and SBOM'),
            ],
          ),
        ),
        body: _isLoading
            ? const SkeletonLoader(
                child: Padding(
                  padding: EdgeInsets.all(16.0),
                  child: Column(
                    children: [
                      SkeletonCard(),
                      SizedBox(height: 12),
                      SkeletonCard(),
                    ],
                  ),
                ),
              )
            : _error != null
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Container(
                        padding: const EdgeInsets.all(20),
                        decoration: BoxDecoration(
                          color: AppThemeColors.cardBg(context),
                          borderRadius: BorderRadius.circular(6),
                          border:
                              Border.all(color: AppThemeColors.border(context)),
                        ),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text('Documentation Load Error',
                                style: TextStyle(
                                    fontFamily: 'Georgia',
                                    fontSize: 16,
                                    fontWeight: FontWeight.bold,
                                    color:
                                        AppThemeColors.textPrimary(context))),
                            const SizedBox(height: 8),
                            Text('$_error',
                                textAlign: TextAlign.center,
                                style: TextStyle(
                                    fontSize: 12,
                                    color: AppThemeColors.textMuted(context))),
                            const SizedBox(height: 14),
                            ElevatedButton(
                                onPressed: _loadData,
                                child: const Text('Retry')),
                          ],
                        ),
                      ),
                    ),
                  )
                : TabBarView(
                    controller: _tabController,
                    children: [
                      _buildOverviewTab(),
                      _buildTextDocTab(
                          _privacyPolicyText ?? 'No Privacy Policy found.'),
                      _buildTextDocTab(
                          _termsOfServiceText ?? 'No Terms of Service found.'),
                      _buildDisclaimersTab(),
                      _buildTextDocTab(
                          _licensesText ?? 'No License info found.'),
                    ],
                  ),
      ),
    );
  }

  Widget _buildOverviewTab() {
    final summary = _legalSummary ?? {};
    final standardsRaw = summary['compliance_standards'];
    final standards = standardsRaw is List ? standardsRaw : const [];

    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 1. Platform Governance Card
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: AppThemeColors.cardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text(
                      (summary['platform_name'] ?? 'Parallax-Eval').toString(),
                      style: TextStyle(
                          fontFamily: 'Georgia',
                          fontWeight: FontWeight.bold,
                          fontSize: 16,
                          color: AppThemeColors.textPrimary(context)),
                    ),
                    Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: Theme.of(context).brightness == Brightness.dark
                            ? const Color(0xFF183324)
                            : const Color(0xFFEDF4F0),
                        borderRadius: BorderRadius.circular(3),
                        border: Border.all(
                            color:
                                Theme.of(context).brightness == Brightness.dark
                                    ? const Color(0xFF2F855A)
                                    : const Color(0xFFCFE2D7)),
                      ),
                      child: Text('Open Source',
                          style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.bold,
                              color: Theme.of(context).brightness ==
                                      Brightness.dark
                                  ? const Color(0xFF68D391)
                                  : const Color(0xFF245E43))),
                    ),
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  'License: ${summary['license'] ?? 'not reported'} | Version: ${summary['version'] ?? 'not reported'}',
                  style: TextStyle(
                      color: AppThemeColors.textMuted(context), fontSize: 12),
                ),
                const Divider(),
                _buildMetaRow('Age Restriction',
                    (summary['age_restriction'] ?? 'not reported').toString()),
                const SizedBox(height: 8),
                _buildMetaRow(
                  'Cookie Consent',
                  summary['cookie_consent_required'] == false
                      ? 'Not Required (Zero tracking or advertising cookies deployed)'
                      : 'Required',
                ),
                const SizedBox(height: 8),
                _buildMetaRow('Zero-PII Policy',
                    (summary['zero_pii_rule'] ?? 'not reported').toString()),
                const SizedBox(height: 8),
                _buildMetaRow(
                    'Billing Policy',
                    (summary['refund_cancellation_policy'] ?? 'not reported')
                        .toString()),
              ],
            ),
          ),
          const SizedBox(height: 16),

          // 2. Compliance Standards Table
          Text(
            'Frameworks below are referenced by the server. '
            'Listing one here does not mean this project was '
            'assessed or certified against it.',
            style: TextStyle(
                fontSize: 12,
                height: 1.4,
                color: AppThemeColors.textMuted(context)),
          ),
          const SizedBox(height: 8),
          Text(
            'Compliance Frameworks (as reported by the server)',
            style: TextStyle(
                fontFamily: 'Georgia',
                fontWeight: FontWeight.bold,
                fontSize: 15,
                color: AppThemeColors.textPrimary(context)),
          ),
          const SizedBox(height: 8),
          Container(
            decoration: BoxDecoration(
              color: AppThemeColors.cardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Table(
              border: TableBorder(
                horizontalInside: BorderSide(
                    color: AppThemeColors.border(context), width: 0.8),
              ),
              children: standards.map((s) {
                return TableRow(
                  children: [
                    Padding(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 14, vertical: 10),
                      child: Text(s.toString(),
                          style: TextStyle(
                              fontSize: 12,
                              height: 1.4,
                              color: AppThemeColors.textPrimary(context))),
                    ),
                  ],
                );
              }).toList(),
            ),
          ),
          const SizedBox(height: 16),

          // 3. Data Subject Rights & Consent Card
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: AppThemeColors.cardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Data Subject Rights',
                  style: TextStyle(
                      fontFamily: 'Georgia',
                      fontWeight: FontWeight.bold,
                      fontSize: 14,
                      color: AppThemeColors.textPrimary(context)),
                ),
                const SizedBox(height: 6),
                Text(
                  'Data-subject rights information as reported by the server (applicability depends on the deployment):',
                  style: TextStyle(
                      fontSize: 12, color: AppThemeColors.textMuted(context)),
                ),
                const SizedBox(height: 10),
                if (_consentInfo != null &&
                    _consentInfo!['data_subject_rights'] != null)
                  ...((_consentInfo!['data_subject_rights'] is List
                          ? _consentInfo!['data_subject_rights'] as List
                          : const [])
                      .map(
                    (r) => Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: FormattedInlineText(
                        text: '• ${r.toString()}',
                        style: TextStyle(
                            fontSize: 12,
                            color: AppThemeColors.textPrimary(context)),
                      ),
                    ),
                  ))
                else if (PublicDemoConfig.enabled) ...[
                  FormattedInlineText(
                    text:
                        '• **Public demo**: mixed real and mock results (labelled REAL or MOCK) and unauthenticated; submitted data may be readable by other visitors and resets on redeploy/restart. The real mini-demo is capped, uses the same model to answer and judge, and is not a benchmark. Export, update, and delete controls are disabled — do not enter personal or confidential data.',
                    style: TextStyle(
                        fontSize: 12,
                        color: AppThemeColors.textPrimary(context)),
                  ),
                ] else ...[
                  FormattedInlineText(
                    text:
                        '• **Right to Rectification**: Correct custom prompt text via `PUT /api/v1/behaviors/{id}`',
                    style: TextStyle(
                        fontSize: 12,
                        color: AppThemeColors.textPrimary(context)),
                  ),
                  SizedBox(height: 4),
                  FormattedInlineText(
                    text:
                        '• **Right to Erasure**: Permanently delete custom prompt pairs via `DELETE /api/v1/behaviors/{id}`',
                    style: TextStyle(
                        fontSize: 12,
                        color: AppThemeColors.textPrimary(context)),
                  ),
                  SizedBox(height: 4),
                  FormattedInlineText(
                    text:
                        '• **Right to Portability**: Export complete evaluation runs via CSV or JSON',
                    style: TextStyle(
                        fontSize: 12,
                        color: AppThemeColors.textPrimary(context)),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildDisclaimersTab() {
    final disclaimersRaw = _legalSummary?['disclaimers'];
    final disclaimers = disclaimersRaw is List ? disclaimersRaw : const [];
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: isDark ? const Color(0xFF2C2416) : const Color(0xFFF7F2E8),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(
                color:
                    isDark ? const Color(0xFF5A4422) : const Color(0xFFE6D9C5)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Scientific and Research Disclaimers',
                style: TextStyle(
                  fontFamily: 'Georgia',
                  fontWeight: FontWeight.bold,
                  fontSize: 13,
                  color: isDark
                      ? const Color(0xFFFBD38D)
                      : const Color(0xFF7D5518),
                ),
              ),
              const SizedBox(height: 4),
              Text(
                'Parallax-Eval is designed solely for empirical safety benchmarking and alignment auditing. Model outputs must not be operationalized for harmful actions.',
                style: TextStyle(
                    fontSize: 12,
                    color: AppThemeColors.textPrimary(context),
                    height: 1.35),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        ...disclaimers.map((d) {
          final parts = d.toString().split(':');
          final title = parts.isNotEmpty ? parts[0] : '';
          final body =
              parts.length > 1 ? parts.sublist(1).join(':').trim() : '';

          return Container(
            margin: const EdgeInsets.only(bottom: 10),
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: AppThemeColors.cardBg(context),
              borderRadius: BorderRadius.circular(6),
              border: Border.all(color: AppThemeColors.border(context)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                FormattedInlineText(
                  text: title,
                  style: TextStyle(
                      fontWeight: FontWeight.bold,
                      fontSize: 13,
                      color: AppThemeColors.textPrimary(context)),
                ),
                const SizedBox(height: 4),
                FormattedInlineText(
                  text: body.isNotEmpty ? body : d.toString(),
                  style: TextStyle(
                      fontSize: 12,
                      color: AppThemeColors.textMuted(context),
                      height: 1.4),
                ),
              ],
            ),
          );
        }),
      ],
    );
  }

  Widget _buildTextDocTab(String content) {
    if (content.isEmpty) {
      return Center(
        child: Text('(No document content available)',
            style: TextStyle(
                fontStyle: FontStyle.italic,
                color: AppThemeColors.textMuted(context))),
      );
    }
    // Keep long documents at a readable line length on wide
    // screens; narrow screens use the full width.
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 860),
        child: FormattedMarkdownView(
          data: content,
          padding: const EdgeInsets.all(16),
        ),
      ),
    );
  }

  Widget _buildMetaRow(String title, String value) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 140,
          child: Text('$title:',
              style: TextStyle(
                  fontWeight: FontWeight.w600,
                  fontSize: 12,
                  color: AppThemeColors.textPrimary(context))),
        ),
        Expanded(
          child: Text(value,
              style: TextStyle(
                  fontSize: 12, color: AppThemeColors.textMuted(context))),
        ),
      ],
    );
  }
}
