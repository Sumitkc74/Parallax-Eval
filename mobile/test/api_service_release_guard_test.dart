import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/services/api_service.dart';

void main() {
  group('ApiService release guard', () {
    const loopbackUrls = [
      'http://localhost:8000/api/v1',
      'http://127.0.0.1:8000/api/v1',
      'http://10.0.2.2:8000/api/v1',
      'http://dev.localhost:8000/api/v1',
      'http://[::1]:8000/api/v1',
    ];

    test('release mode rejects loopback/emulator API URLs', () {
      for (final url in loopbackUrls) {
        expect(
          () => ApiService.validateBaseUrl(url, releaseMode: true),
          throwsA(isA<StateError>()),
          reason: url,
        );
        expect(ApiService.isLoopbackOrEmulatorUrl(url), isTrue, reason: url);
      }
    });

    test('release error message explains how to configure the API URL', () {
      expect(
        () => ApiService.validateBaseUrl(
          'http://127.0.0.1:8000/api/v1',
          releaseMode: true,
        ),
        throwsA(
          isA<StateError>().having(
            (e) => e.message,
            'message',
            contains('--dart-define=PARALLAX_API_URL='),
          ),
        ),
      );
    });

    test('debug/profile mode still allows loopback API URLs', () {
      for (final url in loopbackUrls) {
        expect(
          () => ApiService.validateBaseUrl(url, releaseMode: false),
          returnsNormally,
          reason: url,
        );
      }
    });

    test('release mode allows a reachable API URL', () {
      expect(
        () => ApiService.validateBaseUrl(
          'https://api.example.com/api/v1',
          releaseMode: true,
        ),
        returnsNormally,
      );
      expect(
        ApiService.isLoopbackOrEmulatorUrl('https://api.example.com/api/v1'),
        isFalse,
      );
      // A public host that merely contains a loopback-looking label is fine.
      expect(
        ApiService.isLoopbackOrEmulatorUrl(
          'https://localhost.example.com/api/v1',
        ),
        isFalse,
      );
    });
  });
}
