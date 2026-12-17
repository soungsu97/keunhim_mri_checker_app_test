# EMR 연동 타병원 MRI 중복처방 차단기 (EXE 빌드 패키지 v2)

## 1. Python 설치 없이 EXE 파일 생성하기 (GitHub Actions - 추천)
1. GitHub에 새 저장소(Repository)를 만듭니다 (기본 브랜치 `main` 권장).
2. 이 압축 파일 안의 모든 파일과 폴더를 저장소에 업로드합니다.
   - 주의: `.github/workflows/build.yml` 파일은 숨김 폴더 안에 있어 웹 드래그 업로드 시 누락될 수 있습니다.
   - 누락되었다면 GitHub 저장소에서 **Add file → Create new file**을 눌러 경로를 `.github/workflows/build.yml`로 입력하고 내용을 그대로 붙여넣어 저장하세요.
3. 저장 후 상단 **Actions** 탭으로 이동하면 자동 빌드가 실행됩니다 (수동 실행이 필요하면 **Build Windows EXE → Run workflow** 클릭).
4. 1~2분 뒤 빌드 완료된 항목을 눌러 하단 **Artifacts**의 `MRI중복처방체크-exe`를 다운로드해 압축을 풀면 `MRI중복처방체크.exe` 파일을 바로 사용할 수 있습니다.

## 2. 로컬 Windows PC에서 직접 EXE 파일 생성하기
1. 이 압축 파일을 Windows PC에 풉니다.
2. Python 3.9 이상이 설치되어 있는지 확인합니다.
3. `build_exe.bat` 파일을 더블클릭하면 `dist\MRI중복처방체크.exe` 파일이 자동 생성됩니다.

## 3. EMR 연동 테스트 (로컬 Webhook)
프로그램 실행 중 아래 주소로 JSON POST 요청을 보내면 실시간으로 중복 여부를 판정하여 `BLOCK` / `WARN` / `PASS`를 반환하고, `BLOCK` 시 경고 팝업을 최상단에 띄웁니다.

- URL: `http://127.0.0.1:8765/check`
- 요청 예시:
```json
{
  "patient_id": "P001",
  "body_part": "Brain",
  "order_date": "2026-12-17",
  "contrast": 0
}
```

## 4. 실제 타병원 MRI 이력 연동 시 주의사항
현재 버전은 즉시 테스트할 수 있도록 로컬 SQLite(`mri_history.db`)에 가상 타병원 이력을 넣어두었습니다.
실제 병원 운영 시에는 `evaluate_mri_order()` 함수 내부를 **건강보험심사평가원(HIRA) / 보건복지부 진료정보교류 시스템 / 원내 연동 서버 API** 조회 코드로 교체해야 합니다.
