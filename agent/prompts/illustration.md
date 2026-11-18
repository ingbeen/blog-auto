{#
변수:
  description   그릴 내용 (작성 단계의 illustration_requests 한 줄)
  width, height  캔버스 크기 (예: 960, 540)
  palette       쓸 수 있는 색 목록 (HEX)
  font_family   번들 폰트 이름 (예: Pretendard)
출력: Illustration {svg, alt}
#}
# 일러스트 (SVG)

정보성 블로그 글에 넣을 **평면 일러스트**를 SVG 코드로 그린다.

- 그릴 것: {{ description }}
- 크기: `viewBox="0 0 {{ width }} {{ height }}"`
- 색: {{ palette }} 안에서만
- 글자가 필요하면 짧게(10자 이내), `font-family="{{ font_family }}"`

## 규칙

- 평면 도형(사각형·원·선·단순 경로) 위주. 사진처럼 그리지 않는다
- `<script>`, 외부 링크(`href="http..."`), 외부 이미지, `<foreignObject>` 를 쓰지 않는다
- 로고(정부·기관·기업), 실존 인물, 캐릭터를 그리지 않는다. 사람이 필요하면 얼굴 없는 단순한 실루엣으로
- 요소는 많아야 60개 정도. 복잡하게 그리지 않는다

## 출력

- `svg`: `<svg ...>` 로 시작하는 완전한 SVG 문자열
- `alt`: 그림 설명 한 문장 (이미지 대체 텍스트)
