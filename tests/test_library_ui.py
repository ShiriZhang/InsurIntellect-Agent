"""Real Chromium interactions; explicit model substitutes establish UI contracts only."""
import asyncio
import json
import threading
import pytest
from pathlib import Path
from test_pdf_quality import make_pdf
from ingestion_fakes import LocalEncoderFake
from index_fakes import VectorStoreFake
from test_scoped_query_api import QueryEncoder
from app.services.scoped_query import ScopedQueryProcessor
from ui_harness import serve_library

playwright = pytest.importorskip('playwright.sync_api')

class BrowserGenerator:
    calls=[]
    started=threading.Event()
    release_language_switch=threading.Event()
    def has_credentials(self): return True
    def answer(self,chunks):
        if self.answer_language=='en':
            return '[Conclusion]\nSee [1].\n[Clause evidence]\nSource conditions [1].\n[Uncertainty / boundaries]\nNot a claim promise.'
        return '【结论】\n见 [1]。\n【条款依据】\n条款条件 [1]。\n【不确定/边界】\n不构成理赔承诺。'
    async def agenerate_response(self,q,chunks):
        self.calls.append((q,list(chunks)))
        if 'language switch' in q:
            await self.pause_for_language_switch()
        return {'answer':self.answer(chunks),'success':True}
    async def agenerate_stream(self,q,chunks):
        self.calls.append((q,list(chunks)))
        if 'language switch' in q:
            lines = self.answer(chunks).splitlines(keepends=True)
            yield ''.join(lines[:2])
            await self.pause_for_language_switch()
            yield ''.join(lines[2:])
            return
        if 'slow' in q:
            self.started.set()
            yield 'Partial answer'
            await asyncio.sleep(30)
        yield self.answer(chunks)

    async def pause_for_language_switch(self):
        self.started.set()
        while not self.release_language_switch.is_set():
            await asyncio.sleep(.02)

@pytest.fixture
def ui(tmp_path):
    BrowserGenerator.calls=[]; BrowserGenerator.started.clear()
    BrowserGenerator.release_language_switch.clear()
    with serve_library(tmp_path/'library',embedding_factory=LocalEncoderFake,
                       processor=ScopedQueryProcessor(QueryEncoder,BrowserGenerator),vectors=VectorStoreFake()) as (url,ingestion,deletion):
        with playwright.sync_playwright() as p:
            try: browser=p.chromium.launch(channel='msedge',headless=True)
            except playwright.Error:
                try: browser=p.chromium.launch(headless=True)
                except playwright.Error:
                    try:
                        browser = p.chromium.launch(
                            channel='chrome', headless=True, args=['--disable-crashpad-for-testing']
                        )
                    except playwright.Error:
                        pytest.skip('Install Playwright Chromium, Microsoft Edge, or Google Chrome for browser tests')
            context=browser.new_context(viewport={'width':1440,'height':1000}, locale='zh-CN')
            page=context.new_page()
            errors=[]; page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(url)
            page.get_by_text('The document library is empty.', exact=False).wait_for()
            yield page,tmp_path,ingestion,deletion,url
            assert not errors,errors
            context.close(); browser.close()


def upload(page,root,name='policy.pdf',text='Waiting period is 90 days, except accidents.',pages=None):
    path=make_pdf(root/name,pages or [text])
    page.set_input_files('#uploadFiles',str(path))
    page.wait_for_function("!document.getElementById('uploadFiles').disabled")
    page.wait_for_function("Array.from(document.querySelectorAll('.document-check')).some(c=>!c.disabled)")
    return path


def send(page,q):
    page.fill('#messageInput',q); page.click('#sendBtn')
    page.wait_for_function("document.getElementById('genPill').hidden",timeout=20000)


def test_interface_language_defaults_to_english_and_remembers_keyboard_selection(ui):
    page, _, _, _, _ = ui
    selector = page.get_by_role('combobox', name='Interface language', exact=True)
    assert selector.input_value(timeout=1500) == 'en'
    assert selector.locator('option').all_text_contents() == ['English', '中文']
    selector.press('ArrowDown')
    chinese_selector = page.get_by_role('combobox', name='界面语言', exact=True)
    assert chinese_selector.input_value(timeout=1500) == 'zh-CN'
    page.reload()
    assert chinese_selector.input_value(timeout=1500) == 'zh-CN'
    assert page.title() == 'InsurIntellect · 条款引用问答'
    assert page.locator('html').get_attribute('lang') == 'zh-CN'
    chinese_selector.press('ArrowUp')
    page.reload()
    assert selector.input_value(timeout=1500) == 'en'


@pytest.mark.parametrize('storage_setup', [
    "localStorage.setItem('insur_ui_language', 'fr')",
    """for (const method of ['getItem', 'setItem']) {
      Storage.prototype[method] = () => { throw new Error('Storage blocked'); };
    }""",
])
def test_interface_language_can_switch_with_invalid_or_blocked_storage(ui, storage_setup):
    page, _, _, _, _ = ui
    page.add_init_script(storage_setup)
    page.reload()
    selector = page.get_by_role('combobox', name='Interface language', exact=True)
    assert selector.input_value(timeout=1500) == 'en'
    selector.select_option(label='中文')
    assert page.get_by_role('combobox', name='界面语言', exact=True).input_value(timeout=1500) == 'zh-CN'


def test_localized_home_and_editable_example_on_narrow_screen(ui):
    page, root, _, _, _ = ui
    page.set_viewport_size({'width': 360, 'height': 800})
    selector = page.get_by_role('combobox', name='Interface language', exact=True)
    assert selector.bounding_box()['x'] + selector.bounding_box()['width'] <= 360
    assert page.title() == 'InsurIntellect · Policy Clause Q&A'
    assert page.locator('html').get_attribute('lang') == 'en'
    assert page.get_by_role('button', name='Clear selection').is_visible()

    upload(page, root)
    page.check('.document-check')
    asks = []
    page.on('request', lambda request: asks.append(request.url) if request.url.endswith('/queries/ask') else None)
    editor = page.get_by_role('textbox')
    page.get_by_role('button', name='What is the waiting period?', exact=False).click()
    assert editor.input_value() == 'What is the waiting period?'
    editor.fill('My editable draft')
    selector.press('ArrowDown')
    assert page.title() == 'InsurIntellect · 条款引用问答'
    assert page.locator('html').get_attribute('lang') == 'zh-CN'
    assert page.get_by_role('button', name='清空选择').is_visible()
    assert page.locator('#debugToggle').get_attribute('title') == '显示片段编号和分数'
    assert editor.input_value() == 'My editable draft'
    assert page.is_checked('.document-check')
    page.get_by_role('button', name='等待期是多久？', exact=False).click()
    assert editor.input_value() == '等待期是多久？'
    assert page.get_by_role('button', name='发送').is_enabled()
    assert asks == []
    edited_question = '等待期是多久？请用英文回答。'
    editor.fill(edited_question)
    with page.expect_request(lambda request: request.url.endswith('/queries/ask')) as sent:
        page.get_by_role('button', name='发送').click()
    assert sent.value.post_data_json['question'] == edited_question
    assert sent.value.post_data_json['document_ids'] == [1]
    page.wait_for_function("document.getElementById('genPill').hidden")


def test_upload_selection_persistence_empty_scope_and_pdf_independence(ui):
    page,root,_,_,_=ui
    assert page.is_checked('#streamToggle')
    page.fill('#messageInput','Waiting period?')
    assert page.is_disabled('#sendBtn')
    upload(page,root)
    assert not page.is_checked('.document-check')
    page.check('.document-check'); page.click('[data-preview]')
    assert page.is_checked('.document-check')
    page.select_option('#answerLanguage','en')
    send(page,'What is the waiting period?')
    assert page.locator('.answer-section-label').first.text_content()=='Conclusion'
    assert page.locator('.cite-card').count()>0
    upload(page,root,'second.pdf','Waiting period is 180 days.')
    assert page.locator('.document-check:checked').count()==1
    page.reload(); page.wait_for_selector('.document-check:checked')
    assert page.locator('.document-check:checked').count()==1
    page.click('#clearSelection')
    assert page.locator('.document-check:checked').count()==0
    page.reload(); page.wait_for_selector('.document-check')
    assert page.locator('.document-check:checked').count()==0
    page.fill('#messageInput','Waiting period?'); assert page.is_disabled('#sendBtn')


def test_same_name_id_preview_deletion_and_html_escape(ui):
    page,root,_,deletion,url=ui
    first=upload(page,root,'same.pdf')
    page.check('.document-check')
    send(page,'Waiting period?')
    # Same display name, different original bytes and stable identities.
    second=make_pdf(root/'different.pdf',['Waiting period is 180 days.'])
    page.set_input_files('#uploadFiles',{'name':'same.pdf','mimeType':'application/pdf','buffer':second.read_bytes()})
    page.wait_for_function("document.querySelectorAll('.document-check:not(:disabled)').length===2")
    page.locator('[data-preview]').nth(1).click()
    page.wait_for_function("document.getElementById('pdfSelect').value==='2'")
    labels=page.locator('#pdfSelect option').all_text_contents()
    assert len(set(labels))==2 and all('#' in label for label in labels)
    assert '#1' in page.locator('.cite-card').first.inner_text()
    assert page.locator('.document-check:checked').first.get_attribute('data-id')=='1'
    page.on('dialog',lambda dialog:dialog.accept())
    page.locator('[data-delete]').first.click()
    page.wait_for_selector('.cite-card.is-deleted')
    assert 'Source deleted' in page.locator('.cite-card').first.inner_text()
    assert 'Waiting period' not in page.locator('.cite-card').first.inner_text()
    assert page.locator('.cite-card').first.is_disabled()
    assert page.locator('.document-check:checked').count()==0
    assert page.request.get(url+'/api/v1/documents/1/file').status==410
    page.wait_for_function("document.getElementById('pdfSelect').options.length===1 && document.getElementById('pdfSelect').value==='2'")
    unsafe='<img src=x onerror=alert(1)>.pdf'
    page.set_input_files('#uploadFiles',{'name':unsafe,'mimeType':'application/pdf','buffer':make_pdf(root/'third.pdf',['No cover for war.']).read_bytes()})
    page.wait_for_function("document.querySelectorAll('.document-row').length===3")
    assert page.locator('.document-row img').count()==0
    assert '<img' in page.locator('.document-row').last.inner_text()


def test_scope_changes_create_epochs_without_queries_and_modes(ui):
    page,root,_,_,url=ui
    upload(page,root); upload(page,root,'b.pdf','Waiting period is 180 days.')
    page.locator('.document-check').first.check()
    send(page,'Waiting period?')
    first=page.locator('.message-provenance').last.inner_text()
    page.locator('.document-check').nth(1).check()
    page.locator('.document-check').nth(1).uncheck()
    send(page,'What about accidents?')
    assert page.locator('.message-provenance').last.inner_text()!=first
    assert 'Clarify your question' in page.locator('.kind-badge').last.inner_text()
    page.locator('.document-check').nth(1).check()
    send(page,'Compare waiting periods')
    assert 'Compare documents' in page.locator('#modeStatus').inner_text()
    page.click('#resetBtn')
    send(page,'这些期限呢？')
    assert 'Clarify your question' in page.locator('.kind-badge').last.inner_text()


def test_scope_snapshot_is_frozen_during_stream_and_deletion_interrupts(ui):
    page,root,_,_,_=ui
    upload(page,root); upload(page,root,'b.pdf','Waiting period is 180 days.')
    page.locator('.document-check').first.check()
    page.fill('#messageInput','Waiting period slow'); page.click('#sendBtn')
    page.wait_for_function("document.querySelector('.message.is-assistant').textContent.includes('Partial')")
    page.locator('.document-check').first.uncheck(); page.locator('.document-check').nth(1).check()
    assert '1' in str(BrowserGenerator.calls[0][1][0]['document_id'])
    page.on('dialog',lambda dialog:dialog.accept())
    page.locator('[data-delete]').first.click()
    page.wait_for_function("document.getElementById('genPill').hidden")
    assert 'The source was deleted' in page.locator('.message-notice').last.inner_text()
    assert page.locator('.cite-card').count()==0
    assert page.locator('.document-check:checked').first.get_attribute('data-id')=='2'


def test_page_limit_and_capacity_advisory(ui):
    page,root,ingestion,_,_=ui
    path=make_pdf(root/'too-many.pdf',['Waiting period is 90 days.']*201)
    page.set_input_files('#uploadFiles',str(path))
    page.get_by_text('200-page limit', exact=False).wait_for(timeout=20000)
    assert page.is_disabled('.document-check')
    from sqlalchemy.orm import Session
    from app.models.database_models import Document
    with Session(ingestion.engine) as db:
        for i in range(50): db.add(Document(filename=f'pending-{i}.pdf',processing_status='pending'))
        db.commit()
    page.get_by_text('design capacity of 50 documents', exact=False).wait_for()
    page.get_by_role('combobox', name='Interface language', exact=True).select_option('zh-CN')
    assert '超过 200 页上限' in page.locator('[data-document-id="1"]').inner_text()
    assert '超过 50 份设计规模' in page.locator('#libraryNotice').inner_text()
    assert page.get_by_role('button', name='预览').count() == 51
    assert not page.is_disabled('#uploadFiles')


def test_upload_progress_and_errors_use_current_interface_language(ui):
    page, _, _, _, _ = ui
    held = []

    def hold_upload(route):
        if route.request.method == 'POST':
            held.append(route)
        else:
            route.continue_()

    page.route('**/api/v1/documents', hold_upload)
    name = '中英 Policy.pdf'
    page.set_input_files('#uploadFiles', {'name': name, 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4'})
    page.get_by_text(f'Uploading: {name}', exact=True).wait_for()
    expect = playwright.expect
    expect(page.locator('#uploadFiles')).to_be_disabled()
    page.locator('#interfaceLanguage').select_option('zh-CN')
    expect(page.locator('#uploadStatus')).to_have_text(f'上传中：{name}')
    held[0].fulfill(status=500, json={'detail': 'Internal diagnostics must not be displayed'})
    expect(page.locator('#uploadStatus')).to_have_text(f'{name}：上传失败，请重试。')
    page.locator('#interfaceLanguage').select_option('en')
    expect(page.locator('#uploadStatus')).to_have_text(f'{name}: Upload failed. Try again.')
    page.set_input_files('#uploadFiles', {'name': name, 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4'})
    expect(page.locator('#uploadStatus')).to_have_text(f'Uploading: {name}')
    held[1].fulfill(status=422, json={'detail': {'code': 'damaged_pdf'}})
    expect(page.locator('#uploadStatus')).to_have_text(f'{name}: The PDF is damaged or unreadable.')


def test_fractional_mib_upload_limit_is_displayed_without_rounding(ui):
    page, _, _, _, url = ui
    library = page.request.get(url + '/api/v1/documents').json()
    library['upload_max_bytes'] = 512 * 1024
    page.route('**/api/v1/documents', lambda route: route.fulfill(json=library))
    page.reload()
    expect = playwright.expect
    expect(page.locator('#libraryLimits')).to_contain_text('512 KiB')
    page.set_input_files('#uploadFiles', {
        'name': 'Policy.pdf', 'mimeType': 'application/pdf', 'buffer': b'x' * (512 * 1024 + 1),
    })
    expect(page.locator('#uploadStatus')).to_contain_text('512 KiB upload limit')
    page.select_option('#interfaceLanguage', 'zh-CN')
    expect(page.locator('#uploadStatus')).to_contain_text('超过 512 KiB')


def test_document_error_page_numbers_and_unknown_codes_are_localized(ui):
    page, _, _, _, url = ui
    original = page.request.get(url + '/api/v1/documents').json()
    original['documents'] = [{
        'document_id': 5, 'name': '保单 <Test>.pdf', 'deletion_status': 'none',
        'processing_status': 'failed', 'error_code': 'unreadable_pages', 'error_pages': [2, 7],
    }, {
        'document_id': 6, 'name': 'Unknown error.pdf', 'deletion_status': 'none',
        'processing_status': 'failed', 'error_code': 'unknown_internal_code',
        'error_message': 'Raw internal diagnostic',
    }]
    page.route('**/api/v1/documents', lambda route: route.fulfill(json=original))
    page.reload()
    expect = playwright.expect
    failed = page.locator('[data-document-id="5"]')
    unknown = page.locator('[data-document-id="6"]')
    expect(failed).to_contain_text('保单 <Test>.pdf')
    expect(failed).to_contain_text('Unreadable pages: 2, 7')
    expect(unknown).to_contain_text('Check the file or service and try again.')
    page.locator('#interfaceLanguage').select_option('zh-CN')
    expect(failed).to_contain_text('失败页：2、7')
    expect(unknown).to_contain_text('请检查文件或服务后重试')
    expect(unknown).not_to_contain_text('Raw internal diagnostic')
    expect(unknown).not_to_contain_text('unknown_internal_code')


def test_multi_upload_and_comparison_limit_does_not_limit_ordinary_qa(ui):
    page,root,_,_,_=ui
    paths=[make_pdf(root/f'{i}.pdf',[f'Policy {i}: waiting period is {90+i} days.']) for i in range(6)]
    page.set_input_files('#uploadFiles',[str(path) for path in paths])
    page.wait_for_function("document.querySelectorAll('.document-check:not(:disabled)').length===6",timeout=30000)
    assert page.locator('.document-check:checked').count()==0
    for checkbox in page.locator('.document-check').all(): checkbox.check()
    page.select_option('#queryMode','qa')
    send(page,'Explain waiting periods')
    assert page.locator('.message.is-assistant').count()==1
    page.select_option('#queryMode','compare')
    page.fill('#messageInput','Compare waiting periods'); page.click('#sendBtn')
    assert '5' in page.locator('#errPill').inner_text()
    assert page.locator('.message.is-assistant').count()==1
    page.select_option('#queryMode','auto')
    send(page,'Compare waiting periods')
    assert 'Select no more than 5 documents' in page.locator('#errPill').inner_text()
    assert len(BrowserGenerator.calls)==1


def test_deletion_failure_shows_retry_and_eventually_clears_pdf(ui):
    page,root,_,deletion,_=ui
    upload(page,root); page.check('.document-check'); send(page,'Waiting period?')
    page.wait_for_function("document.getElementById('pdfSelect').value==='1'")
    deletion.fault=lambda stage: (_ for _ in ()).throw(OSError('failure')) if stage=='original' else None
    confirmations = []
    def confirm(dialog):
        confirmations.append(dialog.message)
        dialog.accept()
    page.on('dialog', confirm)
    page.click('[data-delete]')
    page.get_by_role('button', name='Retry deletion').wait_for(timeout=10000)
    assert confirmations[0].startswith('Delete #1')
    assert 'Cleanup incomplete' in page.locator('#documentList').inner_text()
    page.locator('#interfaceLanguage').select_option('zh-CN')
    assert '清理未完成' in page.locator('#documentList').inner_text()
    assert page.locator('[data-delete]').inner_text()=='重试删除'
    assert page.locator('#pdfJsView').is_hidden() and page.locator('#pdfFrame').is_hidden()
    assert page.locator('#evidenceStrip').is_hidden()
    deletion.fault=lambda stage:None
    page.click('[data-delete]')
    assert confirmations[1].startswith('删除 #1')
    page.wait_for_function("document.getElementById('documentList').textContent.includes('来源已删除')",timeout=10000)


def test_stream_without_terminal_is_not_shown_as_completed(ui):
    page,root,_,_,_=ui
    upload(page,root); page.check('.document-check')
    page.route('**/api/v1/queries/ask',lambda route:route.fulfill(status=200,content_type='text/event-stream',body='event: token\ndata: {"type":"token","content":"Partial output"}\n\n'))
    send(page,'Waiting period?')
    assert 'The answer stream ended early' in page.locator('.message-notice').last.inner_text()
    page.select_option('#interfaceLanguage', 'zh-CN')
    assert '答案流提前结束' in page.locator('.message-notice').last.inner_text()
    assert page.locator('.cite-card').count()==0


def test_question_length_validation_is_localized_with_the_limit(ui):
    page, root, _, _, _ = ui
    upload(page, root)
    page.check('.document-check')
    with page.expect_response('**/api/v1/queries/ask') as rejected:
        send(page, 'x' * 1001)
    assert rejected.value.status == 422
    expect = playwright.expect
    expect(page.locator('#errPill')).to_contain_text('1,000 characters')
    expect(page.locator('.message-notice').last).to_contain_text('Shorten it')
    page.select_option('#interfaceLanguage', 'zh-CN')
    expect(page.locator('#errPill')).to_contain_text('1000 个字符')
    expect(page.locator('.message-notice').last).to_contain_text('请缩短后重试')


def test_backend_cancelled_body_keeps_its_answer_language_when_deletion_aborts_stream(ui):
    page, root, _, _, _ = ui
    upload(page, root)
    page.check('.document-check')
    page.select_option('#answerLanguage', 'zh')
    terminal_text = '回答已取消或来源已删除，未完成的输出不可作为完整答案。'
    terminal = {'type': 'end', 'answer_kind': 'cancelled', 'answer': terminal_text,
                'answer_language': 'zh', 'document_ids': [1], 'query_mode': 'qa'}
    start = {'type': 'start', 'answer_language': 'zh', 'query_mode': 'qa'}
    events = f'data: {json.dumps(start)}\n\ndata: {json.dumps(terminal)}\n\n'
    page.evaluate("""events => {
      const fetchNormally = window.fetch.bind(window);
      window.fetch = (url, options) => {
        if (url !== '/api/v1/queries/ask') return fetchNormally(url, options);
        const body = new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(events));
            options.signal.addEventListener('abort', () => {
              controller.error(new DOMException('Stopped', 'AbortError'));
            }, {once: true});
          }
        });
        return Promise.resolve(new Response(body, {headers: {'Content-Type': 'text/event-stream'}}));
      };
    }""", events)
    page.fill('#messageInput', 'What is the waiting period?')
    page.click('#sendBtn')
    expect = playwright.expect
    expect(page.locator('#modeStatus')).to_have_text('Mode used: Standard Q&A')
    expect(page.locator('#genPill')).to_be_visible()
    page.once('dialog', lambda dialog: dialog.accept())
    page.click('[data-delete]')
    expect(page.locator('#genPill')).to_be_hidden()
    answer = page.locator('.answer-content').last
    expect(answer).to_have_text(terminal_text)
    expect(page.locator('.kind-badge')).to_contain_text('Cancelled')
    page.select_option('#interfaceLanguage', 'zh-CN')
    expect(answer).to_have_text(terminal_text)
    expect(answer).to_have_attribute('lang', 'zh-CN')
    expect(page.locator('.kind-badge')).to_contain_text('已取消')



def test_citation_page_jump_renders_correct_original_page(ui):
    page,root,_,_,_=ui
    upload(page,root,pages=['Policy conditions on page one.','Waiting period is 90 days on page two.'])
    page.check('.document-check'); send(page,'Waiting period?')
    page.locator('.cite-card').filter(has_text='p.2').first.click()
    page.wait_for_selector('#pdfJsView:not([hidden])')
    page.wait_for_function("document.getElementById('pageBadge').textContent==='p.2' && document.getElementById('pdfTextLayer').textContent.includes('page two')")
    assert page.locator('.document-check').is_checked()


def test_language_switch_keeps_cited_pdf_page_and_draft_in_place(ui):
    page, root, _, _, _ = ui
    name = '中英 Policy.pdf'
    upload(page, root, name, pages=['Policy conditions on page one.', 'Waiting period is 90 days on page two.'])
    page.check('.document-check')
    page.select_option('#answerLanguage', 'en')
    send(page, 'Waiting period?')
    citation = page.locator('.cite-card').filter(has=page.locator('.cite-page', has_text='p.2')).first
    citation.click()
    expect = playwright.expect
    expect(page.locator('#pdfTextLayer')).to_contain_text('page two')
    marks = page.locator('#pdfHighlightLayer .pdf-highlight-mark')
    expect(marks).not_to_have_count(0)
    mark_count = marks.count()
    expect(page.locator('#pageBadge')).to_have_text('p.2')
    expect(page.locator('#evidenceCite')).to_contain_text(name)
    excerpt = page.locator('#evidenceExcerpt').inner_text()
    assert '90 days on page two' in excerpt
    draft = 'What about 保单 conditions?'
    page.fill('#messageInput', draft)
    requests = []
    page.on('request', lambda request: requests.append(request.url))

    page.select_option('#interfaceLanguage', 'zh-CN')
    expect(page.locator('#pageBadge')).to_have_text('第 2 页')
    expect(page.locator('#evidenceCite')).to_contain_text(f'{name} · #1 · 第 2 页')
    expect(page.locator('#evidenceExcerpt')).to_have_text(excerpt)
    expect(page.locator('#pdfTextLayer')).to_contain_text('page two')
    expect(marks).to_have_count(mark_count)
    expect(page.locator('#pdfSubtitle')).to_have_text('已定位到第 2 页')
    expect(page.locator('#pdfSelect')).to_have_value('1')
    expect(page.locator('.document-check')).to_be_checked()
    expect(page.locator('#messageInput')).to_have_value(draft)
    expect(page.locator('#answerLanguage')).to_have_value('en')

    assert not any(url.endswith(('/file', '/queries/session', '/queries/ask')) for url in requests)
    page.get_by_role('button', name='预览', exact=True).click()
    expect(page.locator('#pdfTextLayer')).to_contain_text('page one')
    page.locator('.cite-card').filter(has=page.locator('.cite-page', has_text='第 2 页')).first.click()
    expect(page.locator('#pdfTextLayer')).to_contain_text('page two')
    expect(marks).to_have_count(mark_count)
    expect(page.locator('#pdfSelect')).to_have_value('1')
    expect(page.locator('#evidenceExcerpt')).to_have_text(excerpt)
    expect(page.locator('#messageInput')).to_have_value(draft)
    page.select_option('#interfaceLanguage', 'en')
    expect(page.locator('#pageBadge')).to_have_text('p.2')
    expect(page.locator('#evidenceExcerpt')).to_have_text(excerpt)



def test_delayed_http_question_cannot_populate_returned_scope(ui):
    page,root,_,_,url=ui
    upload(page,root)
    page.check('.document-check')
    held=[]
    def delay(route): held.append(route)
    page.route('**/api/v1/queries/ask',delay)
    page.fill('#messageInput','Waiting period?'); page.click('#sendBtn')
    page.wait_for_timeout(250)
    assert held
    old_epoch=held[0].request.post_data_json['scope_epoch']
    with page.expect_response(lambda r:'/api/v1/queries/session' in r.url and r.request.post_data_json['document_ids']==[]) as cleared:
        page.click('#clearSelection')
    cleared.value.json()
    with page.expect_response(lambda r:'/api/v1/queries/session' in r.url and r.request.post_data_json['document_ids']==[1]) as restored:
        page.check('.document-check')
    new_epoch=restored.value.json()['scope_epoch']
    assert new_epoch>old_epoch
    held[0].continue_()
    page.wait_for_function("document.getElementById('genPill').hidden")
    assert 'epoch '+str(old_epoch) in page.locator('.message-provenance').last.inner_text()
    page.unroute('**/api/v1/queries/ask',delay)
    send(page,'What about accidents?')
    assert 'Clarify your question' in page.locator('.kind-badge').last.inner_text()


def test_chat_labels_switch_while_answers_and_sources_keep_their_language(ui):
    page, root, _, _, _ = ui
    filename = '中英 Policy.pdf'
    upload(page, root, filename)
    page.check('.document-check')
    page.select_option('#answerLanguage', 'zh')
    with page.expect_request('**/api/v1/queries/ask') as explicit:
        send(page, 'What is the waiting period?')
    assert explicit.value.post_data_json['answer_language'] == 'zh'
    expect = playwright.expect
    answer = page.locator('.answer-sections').last
    body = answer.inner_text()
    assert '结论' in body
    card = page.locator('.cite-card').first
    excerpt = card.locator('.cite-excerpt').inner_text()
    expect(card.locator('.cite-doc')).to_contain_text(filename)
    expect(page.locator('.message-role').last).to_have_text('Assistant')
    expect(page.locator('.cite-ref').first).to_have_attribute('title', 'Open citation [1]')

    page.select_option('#interfaceLanguage', 'zh-CN')
    assert answer.inner_text() == body
    expect(page.locator('.message-role').last).to_have_text('助手')
    expect(card.locator('.cite-page')).to_have_text('第 1 页')
    expect(card.locator('.cite-excerpt')).to_have_text(excerpt)
    expect(page.locator('.cite-ref').first).to_have_attribute('title', '打开引用 [1]')

    page.select_option('#answerLanguage', 'auto')
    with page.expect_request('**/api/v1/queries/ask') as automatic:
        send(page, 'What is the waiting period?')
    assert automatic.value.post_data_json['answer_language'] == 'auto'
    expect(page.locator('.answer-section-label').nth(3)).to_have_text('Conclusion')


@pytest.mark.parametrize('stream', [True, False])
def test_switch_during_an_answer_keeps_the_same_request_and_answer_language(ui, stream):
    page, root, _, _, _ = ui
    expect = playwright.expect
    expect(page.locator('html')).to_have_attribute('lang', 'en')
    page.select_option('#interfaceLanguage', 'zh-CN')
    expect(page.locator('#documentList')).to_contain_text('文档库为空')
    upload(page, root, '保单 Policy.pdf', pages=[
        'Policy conditions on page one.',
        'Waiting period is 90 days, except accidents.',
    ])
    row = page.locator('[data-document-id="1"]')
    expect(row.locator('.document-state')).to_contain_text('可提问')
    with page.expect_response(
        lambda response: response.ok and response.url.endswith('/queries/session')
        and response.request.post_data_json['document_ids'] == [1]
    ) as selection:
        page.check('.document-check')
    selected_scope = selection.value.json()
    expect(page.locator('#scopeStatus')).to_contain_text('本次范围：#1')
    page.select_option('#answerLanguage', 'zh')
    page.locator('#streamToggle').set_checked(stream)
    requests = []
    tracked_paths = ('/queries/session', '/queries/ask')
    page.on('request', lambda request: requests.append(request) if request.url.endswith(tracked_paths) else None)
    try:
        page.fill('#messageInput', 'What is the waiting period? (language switch)')
        page.click('#sendBtn')
        assert BrowserGenerator.started.wait(10)
        expect(page.locator('#genPill')).to_contain_text('生成中')
        answer = page.locator('.answer-content').last
        partial = None
        if stream:
            expect(answer).to_contain_text('见 [1]。')
            partial = answer.inner_text()

        page.select_option('#interfaceLanguage', 'en')
        expect(page.locator('#genPill')).to_contain_text('Generating')
        expect(row.locator('.document-state')).to_contain_text('Ready')
        expect(page.locator('#scopeStatus')).to_contain_text('Scope: #1')
        expect(page.locator('.message-role').last).to_have_text('Assistant')
        expect(page.locator('#answerLanguage')).to_have_value('zh')
        expect(page.locator('.document-check')).to_be_checked()
        if stream:
            assert answer.inner_text() == partial
            expect(answer).to_have_attribute('lang', 'zh-CN')
        elif answer.count():
            pytest.fail('Non-streaming answer rendered before its response was released')

        BrowserGenerator.release_language_switch.set()
        expect(page.locator('#genPill')).to_be_hidden()
        expect(answer).to_contain_text('不构成理赔承诺')
        expect(answer).to_have_attribute('lang', 'zh-CN')
        expect(page.locator('.citations-title').last).to_contain_text('Sources')
        card = page.locator('.cite-card').filter(has=page.locator('.cite-page', has_text='p.2')).first
        expect(card.locator('.cite-doc')).to_contain_text('保单 Policy.pdf')
        expect(card.locator('.cite-excerpt')).to_contain_text('Waiting period is 90 days')
        row.get_by_role('button', name='Preview', exact=True).click()
        expect(page.locator('#pageBadge')).to_have_text('p.1')
        expect(page.locator('#pdfTextLayer')).to_contain_text('Policy conditions on page one.')
        card.click()
        expect(page.locator('#pdfSelect')).to_have_value('1')
        expect(page.locator('#pageBadge')).to_have_text('p.2')
        expect(page.locator('#pdfTextLayer')).to_contain_text('Waiting period is 90 days')
        assert len(requests) == len(BrowserGenerator.calls) == 1
        sent = requests[0].post_data_json
        assert sent['document_ids'] == [1] and sent['answer_language'] == 'zh'
        assert sent['stream'] == stream
        assert sent['session_id'] == selected_scope['session_id']
        assert sent['scope_epoch'] == selected_scope['scope_epoch']
    finally:
        BrowserGenerator.release_language_switch.set()

    page.reload()
    expect(page.locator('html')).to_have_attribute('lang', 'en')
    expect(page.locator('#interfaceLanguage')).to_have_value('en')
    expect(row.locator('.document-state')).to_contain_text('Ready')
    expect(page.locator('.document-check')).to_be_checked()


def test_deleted_pdf_cannot_return_after_async_old_document_destruction(ui):
    page,root,_,_,_=ui
    upload(page,root); upload(page,root,'b.pdf','Waiting period is 180 days.')
    page.evaluate("""() => {
      window.pendingDestroy=[];
      window.releaseDestroyed=()=>window.pendingDestroy.splice(0).forEach(resolve=>resolve());
      window.pdfjsLib={...window.pdfjsLib, getDocument:({url})=>({promise:Promise.resolve({
        numPages:1,
        destroy:()=>url.includes('/1/') ? new Promise(resolve=>{window.pendingDestroy.push(resolve);}) : Promise.resolve(),
        getPage:async()=>({getViewport:()=>({width:100,height:100}),
          render:()=>({promise:Promise.resolve(),cancel:()=>{}}),getTextContent:async()=>({items:[]})})
      })})};
    }""")
    page.locator('[data-preview]').first.click()
    page.wait_for_selector('#pdfJsView:not([hidden])')
    page.locator('[data-preview]').nth(1).click()
    page.wait_for_function('window.pendingDestroy.length>0')
    page.on('dialog',lambda dialog:dialog.accept())
    page.locator('[data-delete]').nth(1).click()
    page.wait_for_function("document.getElementById('pdfJsView').hidden && document.getElementById('pdfFrame').hidden")
    page.evaluate('window.releaseDestroyed()')
    page.wait_for_timeout(200)
    assert page.locator('#pdfJsView').is_hidden() and page.locator('#pdfFrame').is_hidden()
    assert page.locator('#evidenceStrip').is_hidden()



def test_explicit_clear_persists_when_saved_document_is_temporarily_unready(ui):
    page,root,ingestion,_,_=ui
    upload(page,root); page.check('.document-check')
    from sqlalchemy.orm import Session
    from app.models.database_models import Document
    with Session(ingestion.engine) as db:
        db.get(Document,1).processing_status='pending'; db.commit()
    page.reload(); page.wait_for_selector('.document-check:disabled')
    page.click('#clearSelection')
    assert page.evaluate("localStorage.getItem('insur_document_ids')")=='[]'
    with Session(ingestion.engine) as db:
        db.get(Document,1).processing_status='ready'; db.commit()
    page.reload(); page.wait_for_selector('.document-check:not(:disabled)')
    assert not page.is_checked('.document-check')
