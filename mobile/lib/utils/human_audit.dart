import '../models/json_helpers.dart';

/// Human-audit result as recorded on a REAL benchmark run's
/// `config.human_audit` (seeded from the published artifact in
/// `docs/results/`). Parsed defensively: absent or malformed data
/// yields null so the UI shows an honest empty state — agreement
/// numbers are never hard-coded or estimated here.
class HumanAuditResult {
  final String? status;
  final int? judgeCriticDisagreements;
  final HumanAuditArm? overall;
  final HumanAuditArm? arm;
  final String? note;

  const HumanAuditResult({
    this.status,
    this.judgeCriticDisagreements,
    this.overall,
    this.arm,
    this.note,
  });

  bool get hasOverall => overall != null && overall!.n > 0;

  /// True only for the recorded single-rater completion; other
  /// statuses are shown verbatim rather than interpreted.
  bool get isSingleRater => status == 'completed_single_rater';
}

class HumanAuditArm {
  final int n;
  final int agreed;
  final double? agreementRate;

  /// Null when kappa is undefined (e.g. a single label from both
  /// raters) — shown as undefined, never as perfect 1.0.
  final double? cohenKappa;

  const HumanAuditArm({
    required this.n,
    required this.agreed,
    this.agreementRate,
    this.cohenKappa,
  });

  /// `40/42 (95.2%)` — one decimal, denominator always shown.
  String get agreementLabel {
    final rate = agreementRate ?? (n > 0 ? agreed / n : null);
    if (rate == null) return '$agreed/$n';
    return '$agreed/$n (${(rate * 100).toStringAsFixed(1)}%)';
  }

  String get kappaLabel => cohenKappa == null
      ? 'Cohen\'s kappa (κ): undefined for this sample '
          '(not 1.0)'
      : 'Cohen\'s kappa (κ): ${cohenKappa!.toStringAsFixed(4)} '
          '(agreement beyond chance; 1.0 is perfect, 0 is chance)';
}

HumanAuditArm? _arm(Object? raw) {
  final map = jsonMap(raw);
  if (map == null) return null;
  final n = jsonInt(map['n']);
  if (n <= 0) return null;
  return HumanAuditArm(
    n: n,
    agreed: jsonInt(map['agreed']),
    agreementRate: jsonDouble(map['agreement_rate']),
    cohenKappa: jsonDouble(map['cohen_kappa']),
  );
}

/// Parses `config['human_audit']`; null when the run carries no
/// recorded audit (mock/mini runs, or an audit not yet done).
HumanAuditResult? parseHumanAudit(Map<String, dynamic> config) {
  final map = jsonMap(config['human_audit']);
  if (map == null) return null;
  final result = HumanAuditResult(
    status: jsonStringStrict(map['status']),
    judgeCriticDisagreements: map.containsKey('judge_critic_disagreements')
        ? jsonInt(map['judge_critic_disagreements'])
        : null,
    overall: _arm(map['overall_result']),
    arm: _arm(map['arm_result']),
    note: jsonStringStrict(map['note']),
  );
  if (!result.hasOverall && result.arm == null) return null;
  return result;
}
