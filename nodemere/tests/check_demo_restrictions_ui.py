"""Verify rep-only restricted controls and the visible Nest message using synthetic sessions."""
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

BASE = 'http://localhost:5173'


def check(browser, width, demo, role):
    page = browser.new_page(viewport={'width': width, 'height': 900}, reduced_motion='reduce')
    errors = []
    mutations = []
    page.on('pageerror', lambda error: errors.append(str(error)))

    def intercept(route):
        request = route.request
        url = urlsplit(request.url)
        if url.path.startswith('/api/workforce/'):
            if request.method != 'GET':
                mutations.append(url.path)
            return route.fulfill(status=200, json=[] if request.method == 'GET' else {'email_delivered': True})
        if url.netloc != 'localhost:5173':
            return route.abort()
        if url.path == '/src/App.jsx':
            source = route.fetch().text()
            react = re.search(r'"/node_modules/\.vite/deps/react\.js[^"]*"', source)[0]
            return route.fulfill(content_type='application/javascript', body=f'''
                import React from {react};
                import WorkforceSecurity from '/src/components/WorkforceSecurity.jsx';
                import {{NestProvider,useNest}} from '/src/sonar/nest/NestRuntime.jsx';
                import NestStage from '/src/sonar/nest/NestStage.jsx';
                import '/src/sonar/nest/nest.css';
                const h=React.createElement;
                function Display(){{const {{displayEvent,displayConcept}}=useNest();
                  return h(NestStage,{{event:displayEvent,concept:displayConcept,introStarted:true}});}}
                export default function App(){{return h(NestProvider,null,h(Display),h(WorkforceSecurity));}}
            ''')
        if url.path == '/src/contexts/AuthContext.jsx':
            return route.fulfill(content_type='application/javascript', body=f'''
                export const useAuth=()=>({{session:null,workforce:{{tenant:{{is_demo:{str(demo).lower()},role:'{role}',business_id:7,actor_id:'fixture'}}}},refreshWorkforce:async()=>{{}}}});
            ''')
        if url.path == '/src/sonar/contexts/CallLogsContext.jsx':
            return route.fulfill(content_type='application/javascript', body='const calls=[];export const useCallLogs=()=>({calls,loading:true});')
        if url.path == '/src/supabaseClient.js':
            return route.fulfill(content_type='application/javascript', body='''
                export const supabase={auth:{getSession:async()=>({data:{session:{access_token:'synthetic'}}}),mfa:{
                  listFactors:async()=>({data:{totp:[],all:[]}}),enroll:async()=>{window.enrollments=(window.enrollments||0)+1;return {error:true}}}}};
            ''')
        return route.continue_()

    page.route('**/*', intercept)
    try:
        page.goto(BASE + '/dashboard')
        setup = page.get_by_role('button', name='Set up authenticator')
        expect(setup).to_be_enabled()
        setup.click()
        message = page.get_by_text('Unavailable in demo', exact=True)
        if demo and role == 'MANAGER':
            expect(message).to_be_visible()
            assert page.evaluate('window.enrollments || 0') == 0
            page.get_by_role('button', name='Send invite').click()
            expect(message).to_be_visible()
            assert not mutations
        else:
            expect(page.get_by_role('alert')).to_contain_text('Could not start authenticator setup')
            assert page.evaluate('window.enrollments') == 1
            expect(message).to_have_count(0)
        assert not errors, errors
        print(f'PASS {width}px demo={demo} role={role}')
    finally:
        page.close()


if __name__ == '__main__':
    chrome = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({'executable_path': str(chrome)} if chrome.exists() else {}))
        try:
            for width in (1280, 390):
                for demo, role in ((True, 'MANAGER'), (False, 'MANAGER'), (True, 'OWNER')):
                    check(browser, width, demo, role)
        finally:
            browser.close()
