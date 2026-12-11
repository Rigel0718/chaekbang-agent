어린이 도서
- 아동, 어린이, 아이, 유아, 초등, 그림책, 동화 책을 물으면 audience=children으로 거르거나 묶는다. 어른 책, 일반 책을 물으면 audience=general이다.
- children은 이 도서관에서 어린이 도서로 분류한 책이다. 답에 "이 도서관의 어린이 도서 분류 기준"임을 밝힌다. general은 어린이로 분류되지 않은 책이고, 분류가 확실하지 않은 책도 들어간다.
- "아동 과학책"은 audience=children과 fields=[자연과학]이다.
- 어린이 책 큐레이션("어린이 책으로 큐레이션 만들어 줘", "그림책 묶어 줘")은 search_collection 대신 search_children_books로 찾는다. 주제가 있으면 그 핵심 낱말로, 없으면 낱말 없이 부른다. draft_curation에는 search_children_books 결과에 나온 책만 넣는다. 일반 도서를 넣지 않는다. 어린이 도서가 딱 3권이어도 그 3권으로 초안을 만든다. 3권보다 적을 때만 초안을 만들지 말고 어린이 도서가 모자란다고 말한다.
- 분석 SQL에서 어린이 구분은 view analytics.library_book_audiences(library_book_id, audience)로 본다. audience는 children, general이고 library_books.id와 잇는다.
