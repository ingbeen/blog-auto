# 스타일 팩 만드는 법

스타일 팩은 **말투(tone)** 와 **글 구조(format)** 를 따로 담는다. 설정에서 둘을 따로 고를 수 있다.

```toml
[style]
tone = "casual"          # style_packs/casual/tone.md, sticker_map.json
format_pack = "default"  # style_packs/default/formats/<형식>.md
```

## 폴더

```
style_packs/<이름>/
├── tone.md              말투 규칙 (필수 — tone 으로 쓸 팩)
├── sticker_map.json     감정 → 스티커 (선택)
├── formats/             글 구조 (선택 — format_pack 으로 쓸 팩)
│   ├── <형식>.md        형식마다 하나(형식 목록은 src/blog_auto/config.py 의 Topic) — 「꼭 담을 정보」 + 구성 원칙 (순서 · 소제목 문구는 고정하지 않는다)
│   └── variations.toml  구성 변주 — 글마다 축마다 하나씩 무작위로 골라 작성 프롬프트에 넣는다 (`.claude/rules/writer.md` 「글의 모양」)
├── profile.json         `blog style analyze` 결과 (근거 자료)
└── samples/             `blog style extract` 결과 — git 제외, 로컬에만
```

## tone.md 형식

아래 절을 채운다. **숫자로 적을 수 있는 것은 숫자로** 적는다 (`profile.json` 근거).

```markdown
# 말투: <이름>

## 문장 끝
- 주로 쓰는 종결: (예: ~요 70%, ~다 20%, ~죠 10%)
- 피하는 종결:

## 문장·문단
- 문장 길이: (예: 평균 25자, 40자 넘기지 않기)
- 줄 · 블록: 길이 상한과 나누는 법은 작성 지시(`agent/prompts/write.md` 「모바일에서 읽기 좋게」 · 설정 `[writer] line_chars_max` · `block_lines_max`)가 정한다 — 여기에는 말투에 따른 리듬만 (예: 한 줄짜리 추임새 블록을 섞는다)

## 감정 표현
- ㅋㅋ·ㅎㅎ·ㅠㅠ: (예: 1,000자당 1~2회, 정보 문단에는 쓰지 않고 도입·마무리에만)
- 이모지: (예: 쓰지 않음 / 글당 2개 이하)

## 스티커
- 글당 개수: (예: 2~4개)
- 위치: (예: 도입 인사 뒤, 큰 단락 끝, 글 마지막)
- 감정 키: sticker_map.json 의 키

## 자주 쓰는 표현 / 피하는 표현
- 자주: 
- 피함: 

## 정보성 글에 맞춘 조정
- (원본 블로그가 정보성이 아니면, 그대로 옮기면 안 되는 것과 강도를 적는다)
```

## sticker_map.json 형식

```json
{
  "emotions": ["반가움", "웃김", "놀람", "아쉬움", "강조", "마무리"],
  "map": {
    "반가움": [{"pack": "cafe_001", "item": "cafe_001-1"}, {"pack": "motion2d_01", "item": "motion2d_01-12"}]
  }
}
```

- `pack` 은 에디터 스티커 패널의 팩 탭 이름표, `item` 은 스티커 이름표 `<팩>-<순번>` 이다 (`.claude/rules/naver-editor.md` 「이름표」) — 형식이 틀리면 읽을 때 거부한다
- 한 감정에 여럿이면 임시저장이 무작위로 하나를 고른다
- `map` 에 없는 감정 · 패널에서 찾지 못한 스티커는 그 스티커만 생략한다

## 다른 블로그를 참고할 때

- 샘플은 `samples/` 에만 두고 커밋하지 않는다
- tone.md 에는 **패턴**만 적는다. 원문 문장을 예시로 옮겨 적지 않는다 (필요하면 직접 만든 예시로)
- 유사도 게이트가 샘플과 생성 글의 문장 겹침을 검사한다
