"""Carry individually verified source ASR spellings into fresh montage QA.

Never invents equivalences or edits raw ASR. A caller must rebuild each source
decision/proposal before calling this helper. Positions are normalized token
positions within the same exact source clip, not a global fuzzy word list.
Numbers, protected polarity and any additions/deletions remain strict.
"""
import copy
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def differences(expected, raw, normalized, review):
    first, _ = review.recognition_tokens(raw)
    second, _ = review.recognition_tokens(normalized)
    reference = review.tokens(expected)
    if (len(first) != len(second) or second != reference or
            review.protected_sequence(first) != review.protected_sequence(second) or
            [x for x in first if review.numerical(x)] != [x for x in second if review.numerical(x)]):
        raise ValueError('Source variant is not complete or changes protected content')
    return [{'tokenIndex': i, 'before': a, 'after': b} for i, (a, b) in enumerate(zip(first, second)) if a != b]


def from_checked(episode, checked, review):
    """Derive only decisions already revalidated by the real splice preflight."""
    clips = {x['turn']: x for x in checked['clips']}
    result = {}; model_turn = 0
    for source_turn, turn in enumerate(episode['turns']):
        if turn.get('type') == 'pause':
            model_turn += 1; continue
        contribution = clips[source_turn]
        parts = [contribution] if contribution['origin'] == 'original' else contribution['chunks']
        for part in parts:
            entry = {'sourceTurn': source_turn, 'clipSha256': part['clipSha256'], 'text': part['text'], 'models': {}}
            decision = part.get('decision')
            if decision:
                path = Path(decision['decisionProofPath'])
                if digest(path) != decision['decisionProofSha256']:
                    raise ValueError('Source decision proof changed')
                proof = json.loads(path.read_bytes())
                if proof.get('clipSha256') != part['clipSha256'] or proof.get('turn') != source_turn:
                    raise ValueError('Source variant belongs to another clip')
                for model in ('whisper', 'parakeet'):
                    data = proof['models'][model]
                    entry['models'][model] = differences(part['text'], data['rawWords'], data['normalizedWords'], review)
                entry['evidenceSha256'] = decision['decisionProofSha256']
            elif part.get('scopedVariantProposalSha256'):
                proof_path = Path(part['proofPath'])
                proposal_path = proof_path.parent / ('variant-proposal-turn-%04d.json' % part['turn'])
                if digest(proof_path) != part['proofSha256'] or digest(proposal_path) != part['scopedVariantProposalSha256']:
                    raise ValueError('Retake variant proof changed')
                proof, proposal = (json.loads(p.read_bytes()) for p in (proof_path, proposal_path))
                if (proposal.get('proofSha256') != part['proofSha256'] or proposal.get('clipSha256') != part['clipSha256'] or
                        proposal.get('expectedText') != part['text'] or proposal.get('sourceTurn') != source_turn):
                    raise ValueError('Retake variant is not source bound')
                operations = proposal.get('proposedOperations', [proposal.get('proposedOperation')])
                for model in ('whisper', 'parakeet'):
                    raw = proof[model + 'Words']; normalized = copy.deepcopy(raw)
                    for operation in operations:
                        if not isinstance(operation, dict):
                            raise ValueError('Invalid source operation')
                        if operation['model'] != model:
                            continue
                        index = operation['zeroBasedTokenIndex']
                        if (type(index) is not int or not 0 <= index < len(raw) or operation.get('count') != 1 or
                                raw[index]['word'].lower() != operation['from']):
                            raise ValueError('Retake source token changed')
                        normalized[index]['word'] = operation['to']
                    entry['models'][model] = differences(part['text'], raw, normalized, review)
                entry['evidenceSha256'] = part['scopedVariantProposalSha256']
            if entry['models']:
                result[model_turn] = entry
            model_turn += 1
    return result


def normalize_fresh(text, words, operations, review):
    """A fresh whole-recording ASR must match the same pinned token positions."""
    reference = review.tokens(text)
    observed, owners = review.recognition_tokens(words)
    if (len(reference) != len(observed) or review.protected_sequence(reference) != review.protected_sequence(observed) or
            [x for x in reference if review.numerical(x)] != [x for x in observed if review.numerical(x)]):
        raise ValueError('Fresh transcript changes count, number or polarity')
    normalized = copy.deepcopy(words); seen = set()
    for operation in operations:
        index = operation.get('tokenIndex')
        if (type(index) is not int or index in seen or not 0 <= index < len(reference) or
                reference[index] != operation.get('after') or observed[index] not in (operation.get('before'), operation.get('after'))):
            raise ValueError('Fresh source variant differs from pinned position')
        seen.add(index)
        if observed[index] == reference[index]:
            continue
        owner = owners[index]
        if owners.count(owner) != 1:
            raise ValueError('Variant cannot replace a multi-token word')
        normalized[owner]['word'] = operation['after']
    if review.recognition_tokens(normalized)[0] != reference:
        raise ValueError('Fresh transcript has an unapproved source difference')
    return normalized
