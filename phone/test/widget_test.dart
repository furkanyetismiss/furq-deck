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
    test('accepts a Furq! deck reply with optional MAC', () {
      final pc = parseDiscoveryReply('{"app":"pcdeck","name":"MY-PC","port":8765,"mac":"AA:BB:CC:DD:EE:FF"}', '192.168.1.10');
      expect(pc?.name, 'MY-PC');
      expect(pc?.host, '192.168.1.10:8765');
      expect(pc?.mac, 'AA:BB:CC:DD:EE:FF');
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

  group('Wake-on-LAN', () {
    test('parseMac validates colon and dash formats', () {
      expect(parseMac('AA:BB:CC:DD:EE:FF'), [0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF]);
      expect(parseMac('01-23-45-67-89-ab'), [0x01, 0x23, 0x45, 0x67, 0x89, 0xAB]);
      expect(parseMac('invalid'), isNull);
      expect(parseMac('AA:BB:CC'), isNull);
    });
    test('buildWolPacket produces valid 102-byte magic packet', () {
      final mac = parseMac('AA:BB:CC:DD:EE:FF')!;
      final pkt = buildWolPacket(mac);
      expect(pkt.length, 102);
      expect(pkt.sublist(0, 6), everyElement(0xFF));
      expect(pkt.sublist(6, 12), mac);
      expect(pkt.sublist(96, 102), mac);
    });
  });
}

