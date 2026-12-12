import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

class ConceptChainSection extends StatelessWidget {
  final Map<String, dynamic> chain;

  const ConceptChainSection({super.key, required this.chain});

  Uri? _source(Object? value) {
    final uri = value is String ? Uri.tryParse(value) : null;
    return uri != null && uri.scheme == 'https' && uri.host.isNotEmpty
        ? uri
        : null;
  }

  @override
  Widget build(BuildContext context) {
    final rawNodes = chain['nodes'];
    if (rawNodes is! List) return const SizedBox.shrink();
    final nodes = <Widget>[];
    for (final node in rawNodes.whereType<Map>()) {
      final name = node['name_bn'];
      final facts = node['facts'];
      if (node['unverified'] != false || name is! String ||
          name.trim().isEmpty || facts is! List) {
        continue;
      }
      final evidence = <Widget>[];
      for (final fact in facts.whereType<Map>()) {
        final text = fact['text'];
        final source = _source(fact['source_url']);
        if (text is! String || text.trim().isEmpty || source == null) continue;
        evidence.addAll([
          Text(text),
          TextButton(
            onPressed: () => launchUrl(source),
            child: Text(fact['source_name']?.toString() ?? 'সূত্র'),
          ),
        ]);
      }
      if (evidence.isEmpty) continue;
      final quizzes = chain['quizzes'];
      final questions = quizzes is Map ? quizzes[node['id']] : null;
      final question = questions is List && questions.isNotEmpty
          ? questions.first
          : null;
      nodes.add(Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(name, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 6),
          ...evidence,
          if (question is Map) _Practice(question: question),
        ],
      ));
    }
    if (nodes.length < 2) return const SizedBox.shrink();
    final intro = chain['intro_bn'];
    final introSource = _source(chain['intro_source_url']);
    return Padding(
      padding: const EdgeInsets.only(top: 24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('ধারণার যোগসূত্র', style: Theme.of(context).textTheme.titleLarge),
          if (intro is String && introSource != null) ...[
            Text(intro),
            TextButton(onPressed: () => launchUrl(introSource), child: const Text('খবরের সূত্র')),
          ],
          for (var i = 0; i < nodes.length; i++) ...[
            if (i > 0) const Icon(Icons.arrow_downward, size: 16),
            const SizedBox(height: 12),
            nodes[i],
          ],
        ],
      ),
    );
  }
}

class _Practice extends StatelessWidget {
  final Map question;

  const _Practice({required this.question});

  @override
  Widget build(BuildContext context) {
    final stem = question['question'];
    final choices = question['options'];
    final answer = question['correct_index'];
    final explanation = question['explanation'];
    if (stem is! String || choices is! List || answer is! int ||
        answer < 0 || answer >= choices.length || choices.any((c) => c is! String)) {
      return const SizedBox.shrink();
    }
    return Material(
      type: MaterialType.transparency,
      child: ExpansionTile(
        tilePadding: EdgeInsets.zero,
        title: Text(stem),
        children: [
          for (final choice in choices) ListTile(dense: true, title: Text(choice as String)),
          ListTile(
            title: Text('সঠিক উত্তর: ${choices[answer]}'),
            subtitle: explanation is String ? Text(explanation) : null,
          ),
        ],
      ),
    );
  }
}
