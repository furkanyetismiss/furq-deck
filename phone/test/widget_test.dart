import 'package:flutter_test/flutter_test.dart';
import 'package:pc_deck/main.dart';

void main() {
  group('normalizeHost', () {
    test('adds default port to bare IP', () {
      expect(normalizeHost('192.168.1.10'), '192.168.1.10:8765');
    });
    test('keeps explicit port and strips scheme/slash', () {
      expect(normalizeHost(' http://192.168.1.5:9000/ '), '192.168.1.5:9000');
    });
    test('rejects paths, bad ports and junk', () {
      expect(normalizeHost('192.168.1.5/admin'), isNull);
      expect(normalizeHost('192.168.1.5:70000'), isNull);
      expect(normalizeHost('a b'), isNull);
      expect(normalizeHost(''), isNull);
    });
  });

  group('isValidCode', () {
    test('accepts exactly six digits', () {
      expect(isValidCode('123456'), isTrue);
      expect(isValidCode(' 123456 '), isTrue);
    });
    test('rejects other input', () {
      expect(isValidCode('12345'), isFalse);
      expect(isValidCode('12345a'), isFalse);
      expect(isValidCode('1234567'), isFalse);
    });
  });

  group('parseDiscoveryReply', () {
    test('accepts a Furq! deck reply', () {
      final pc = parseDiscoveryReply('{"app":"pcdeck","name":"MY-PC","port":8765}', '192.168.1.10');
      expect(pc?.name, 'MY-PC');
      expect(pc?.host, '192.168.1.10:8765');
    });
    test('falls back to the address when the name is empty', () {
      expect(parseDiscoveryReply('{"app":"pcdeck","name":"","port":8765}', '10.0.0.2')?.name, '10.0.0.2');
    });
    test('ignores other apps, bad ports and junk', () {
      expect(parseDiscoveryReply('{"app":"other","port":8765}', '1.2.3.4'), isNull);
      expect(parseDiscoveryReply('{"app":"pcdeck","port":99999}', '1.2.3.4'), isNull);
      expect(parseDiscoveryReply('not json', '1.2.3.4'), isNull);
    });
  });
}

