import 'services/ota_updater.dart';

/// Compile-time build metadata injected via `--dart-define`:
///   flutter build apk --release \
///     --dart-define=APP_VERSION=1.2.0 \
///     --dart-define=APP_BUILD=6 \
///     --dart-define=APP_COMMIT=c4829bc
class AppBuildInfo {
  static const String definedVersion = String.fromEnvironment('APP_VERSION');
  static const String definedBuild = String.fromEnvironment('APP_BUILD');
  static const String definedCommit = String.fromEnvironment('APP_COMMIT');

  /// Fallback version when running debug/desktop builds without `--dart-define`
  /// and without Android's native `PackageInfo` channel.
  static const String fallbackVersion = '1.2.0';
  static const int fallbackBuildNumber = 6;

  static String formatVersion({
    InstalledAppVersion? installed,
    String? versionOverride,
    int? buildOverride,
    String? commitOverride,
  }) {
    final version = _nonEmpty(versionOverride) ??
        _nonEmpty(installed?.versionName) ??
        _nonEmpty(definedVersion) ??
        fallbackVersion;
    final build = buildOverride ??
        installed?.buildNumber ??
        int.tryParse(definedBuild.trim()) ??
        fallbackBuildNumber;
    final commit = _shortCommit(commitOverride ?? definedCommit);
    final base = build > 0 ? 'v$version+$build' : 'v$version';
    return commit != null ? '$base · $commit' : base;
  }

  static String? shortCommit([String? raw]) =>
      _shortCommit(raw ?? definedCommit);

  static String? _nonEmpty(String? s) {
    final t = s?.trim() ?? '';
    return t.isEmpty ? null : t;
  }

  static String? _shortCommit(String? raw) {
    final t = raw?.trim() ?? '';
    if (t.isEmpty) return null;
    if (RegExp(r'^[0-9a-fA-F]{7,40}$').hasMatch(t)) {
      return t.substring(0, 7).toLowerCase();
    }
    return t.length > 24 ? t.substring(0, 24) : t;
  }
}
