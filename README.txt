GitHub 적용 방법
1. ZIP 압축을 풉니다.
2. 저장소 main 루트에 update_news.py, collect_portal.py, bid_filter.py 세 파일을 업로드하고 기존 파일 교체를 커밋합니다.
3. 기존 news.yml, index.html, requirements.txt는 유지합니다. workflow가 collect_portal.py를 실행해야 합니다.
4. Actions에서 Update MICE News and Bids를 실행합니다.
제주 교육·연수를 포함한 키워드로 수집하고 요청한 제외 항목이 제목에 있으면 제외합니다.
차량 임차·임대는 단순 임차를 놓치지 않도록 제목 기준으로 모두 제외합니다.
공고명에 포함된 단어 기준이므로 상세 과업에만 등장하는 제외 항목은 자동 판별하지 못합니다.
기존 사이트 배포 권한과 API Secrets는 그대로 사용합니다.
