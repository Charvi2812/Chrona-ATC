"""Network access only in explicit setup."""
import argparse
import hashlib
import os
from pathlib import Path
import tarfile
import urllib.request

HOME = Path(os.environ['LOCALAPPDATA']) / 'Chrona' / 'Assistant'
MODELS = HOME / 'models'
KWS = MODELS / 'wake'
NAME = 'sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01'
SHA = 'f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a'


def install_wake(offline=False):
    import sentencepiece
    KWS.mkdir(parents=True, exist_ok=True)
    archive = MODELS / 'gigaspeech.tar.bz2'
    if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        if offline:
            raise ValueError('Missing verified wake archive')
        url = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/' + NAME + '.tar.bz2'
        urllib.request.urlretrieve(url, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        raise ValueError('Wake archive checksum mismatch')
    with tarfile.open(archive, 'r:bz2') as tar:
        files = {'README.md':'README.md', 'tokens.txt':'tokens.txt', 'bpe.model':'bpe.model'}
        for part in ('encoder', 'decoder', 'joiner'):
            suffix = '.onnx' if part == 'decoder' else '.int8.onnx'
            files[part+'.onnx'] = part + '-epoch-12-avg-2-chunk-16-left-64' + suffix
        for dst, src in files.items():
            (KWS/dst).write_bytes(tar.extractfile(NAME+'/'+src).read())
    bpe = sentencepiece.SentencePieceProcessor(model_file=str(KWS/'bpe.model'))
    vocab = {row.rsplit(' ', 1)[0] for row in (KWS/'tokens.txt').read_text(encoding='utf8').splitlines()}
    lines = []
    phrases = {
        'HEY_CHRONA': ('HEY CHRONA', 'HEY KRONA', 'HEY CRO NA', 'HEY KRUNA', 'HEY CRONA',
                       'HEY KRO NA', 'HEY CHRO NA', 'HAKE RENA', 'HAYKRUNNA', 'HAYKRUNOCK'),
        'HEY_ATC': ('HEY ATC', 'HEY A T C', 'HEY A TC', 'HEY AT C', 'HEY ATTC',
                    'HEY EIGHT C', 'HEY T C', 'HE EIGHTY C', 'HEY A D C', 'HEY EIGHTY C'),
    }
    for label, phrase in ((k, v) for k, variants in phrases.items() for v in variants):
        pieces = bpe.encode(phrase, out_type=str)
        if not pieces or not set(pieces) <= vocab or '<unk>' in pieces:
            raise ValueError('Incompatible keyword vocabulary')
        lines.append(' '.join(pieces) + ' @' + label)
    target = KWS/'keywords.tmp'
    target.write_text('\n'.join(lines)+'\n', encoding='utf8')
    target.replace(KWS/'keywords.txt')
    print('Wake sequences:', len(lines), *phrases)


def default_model():
    return 'small' if all((MODELS/'small'/name).is_file() for name in
                           ('model.bin','config.json','tokenizer.json','vocabulary.txt')) else 'base'


def install_speech(size):
    from huggingface_hub import snapshot_download
    folder = MODELS/size
    revision = {'base':'ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66',
                'small':'536b0662742c02347bc0e980a01041f333bce120'}.get(size)
    snapshot_download(revision=revision, repo_id='Systran/faster-whisper-'+size, local_dir=folder,
                      allow_patterns=['model.bin','tokenizer.json','config.json','vocabulary.txt','preprocessor_config.json'])
    for f in ['model.bin','tokenizer.json','config.json','vocabulary.txt']:
        if not (folder/f).is_file():
            raise ValueError('Missing '+f)
    print('Speech model ready:', size)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--speech', choices=['tiny','base','small','skip'], default='base')
    parser.add_argument('--skip-wake', action='store_true')
    args = parser.parse_args()
    if not args.skip_wake:
        install_wake()
    if args.speech != 'skip':
        install_speech(args.speech)
