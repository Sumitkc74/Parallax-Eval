/// App version shown in the UI.
///
/// [version] is kept in sync with `version:` in pubspec.yaml
/// (currently `0.1.0+2`, aligned with the backend
/// `VERSION` for the planned first release; no tag has been
/// cut yet -- see docs/RELEASES.md); there is no package-info dependency, so
/// this constant is the single display source for the version.
///
/// Build number, commit, and build date are NOT hardcoded: they
/// come from `--dart-define` values supplied by the build that
/// produced this binary:
///
///   flutter build web --release \
///     --dart-define=PARALLAX_BUILD=<build-number> \
///     --dart-define=PARALLAX_COMMIT=<git-commit> \
///     --dart-define=PARALLAX_BUILD_DATE=<yyyy-mm-dd>
///
/// (plus the existing PARALLAX_PUBLIC_DEMO / PARALLAX_API_URL
/// defines the deploy builds already pass).
///
/// Deploy wiring: `scripts/build-vercel-demo.sh` passes commit
/// (VERCEL_GIT_COMMIT_SHA), build count, and UTC build date;
/// `Dockerfile.demo` stamps the build date and takes
/// PARALLAX_BUILD/PARALLAX_COMMIT as build args (empty when the
/// builder does not supply them).
///
/// When a define is absent the label says so plainly
/// ("dev build, commit not recorded") and no date is shown --
/// a stale hardcoded date must never be presented as the build
/// or release date of the running binary.
class AppVersion {
  static const String version = '0.1.0';

  /// Build number from `--dart-define=PARALLAX_BUILD`, or '' when
  /// the build did not record one.
  static const String build = String.fromEnvironment('PARALLAX_BUILD');

  /// Source commit from `--dart-define=PARALLAX_COMMIT`, or ''
  /// when the build did not record one.
  static const String commit = String.fromEnvironment('PARALLAX_COMMIT');

  /// Build date from `--dart-define=PARALLAX_BUILD_DATE`, or ''
  /// when the build did not record one. [releaseDate] keeps the
  /// previous name for existing call sites; it is a build date,
  /// and empty means "not recorded", never a default date.
  static const String buildDate = String.fromEnvironment('PARALLAX_BUILD_DATE');
  static const String releaseDate = buildDate;

  /// e.g. `v0.1.0 (build 42, commit abc1234)`, or the honest
  /// fallback `v0.1.0 (dev build, commit not recorded)` when the
  /// build recorded neither a build number nor a commit.
  /// Const expression (not [labelFor]) so existing `const Text`
  /// call sites keep compiling; [labelFor] mirrors this logic
  /// for tests -- keep the two in sync.
  static const String label = build == '' && commit == ''
      ? 'v$version (dev build, commit not recorded)'
      : build == ''
          ? 'v$version (commit $commit)'
          : 'v$version (build $build'
              '${commit == '' ? ', commit not recorded' : ', commit $commit'})';

  /// [label] plus the build date, but only when the build
  /// actually recorded one; otherwise just [label] (no date is
  /// invented).
  /// e.g. `v0.1.0 (build 42, commit abc1234) | 2026-12-27`.
  static const String labelWithReleaseDate =
      buildDate == '' ? label : '$label | $buildDate';

  /// Pure version of the label logic, for tests (the real values
  /// are compile-time defines and cannot vary at runtime).
  /// Mirrors [label] / [labelWithReleaseDate]; keep in sync.
  static String labelFor({
    String build = '',
    String commit = '',
    String buildDate = '',
  }) {
    final base = build.isEmpty && commit.isEmpty
        ? 'v$version (dev build, commit not recorded)'
        : build.isEmpty
            ? 'v$version (commit $commit)'
            : 'v$version (build $build'
                '${commit.isEmpty ? ', commit not recorded' : ', commit $commit'})';
    return buildDate.isEmpty ? base : '$base | $buildDate';
  }
}
