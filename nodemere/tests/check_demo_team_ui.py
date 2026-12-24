"""Exercise the invite and Locker UI on localhost:5173 using synthetic API responses."""
from urllib.parse import urlsplit
import re
import os
import io
from PIL import Image
from playwright.sync_api import sync_playwright, expect

BASE='http://localhost:5173'
EMAIL='rep@example.org'
TOKEN='a'*43


def check(browser, width):
    page=browser.new_page(viewport={'width':width,'height':900})
    actions=[]
    errors=[]
    page.on('pageerror',lambda error:errors.append(str(error)))
    members=[{'id':'demo-rep','name':'Demo Rep','email':EMAIL,'enabled':True,'online':True,'joined_at':'2026-12-23T12:00:00Z','last_active_at':'2026-12-23T12:01:00Z'}]
    invitations=[]
    role={'value':'owner'}
    def intercept(route):
        request=route.request
        url=urlsplit(request.url)
        path=url.path
        if path.startswith('/api/demo/'):
            if request.method=='OPTIONS':return route.fulfill(status=200,headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'*','Access-Control-Allow-Methods':'GET,POST,OPTIONS'})
            def result(data,status=200):return route.fulfill(status=status,json=data,headers={'Access-Control-Allow-Origin':'*'})
            if path=='/api/demo/status':return result({'role':role['value'],'business':{'name':'Demo','demo_state':'ready','demo_generation':1},'viewers':[],'history':[]})
            if path=='/api/demo/snapshots':return result({'items':[],'cleanup':[]})
            if path=='/api/demo/team':return result({'reps':members,'invites':invitations})
            if path=='/api/demo/team/preview':return result({'email':EMAIL})
            if path=='/api/demo/team/join':
                actions.append(('join',request.post_data_json));return result({'joined':True})
            if path=='/api/demo/team/invitations':
                body=request.post_data_json
                invitations.append({'id':'invite-1','label':body['label'],'email':body['email'],'created_at':'2026-12-23T12:00:00Z','expires_at':'2099-01-01T12:00:00Z'})
                return result({'id':'invite-1','token':TOKEN})
            if path.endswith('/revoke'):
                invitations[0]['revoked_at']='2026-12-23T12:00:00Z';return result({'ok':True})
            if path.endswith('/disable') or path.endswith('/enable'):
                members[0]['enabled']=path.endswith('/enable');members[0]['online']=members[0]['enabled'];return result({'ok':True})
            if path.endswith('/password'):
                actions.append(('password',request.post_data_json));return result({'ok':True})
            return result({'detail':'Unknown fixture request'},404)
        if url.netloc != 'localhost:5173':return route.abort()
        if path=='/src/App.jsx':
            source=route.fetch().text()
            react=re.search(r'"/node_modules/\.vite/deps/react\.js[^"]*"',source)[0]
            router=re.search(r'"/node_modules/\.vite/deps/react-router-dom\.js[^"]*"',source)[0]
            return route.fulfill(content_type='application/javascript',body=f'''
              import React from {react};import {{BrowserRouter,Routes,Route}} from {router};
              import {{Locker}} from '/src/sonar/components/DemoControl.jsx';
              import DemoInvitePage from '/src/pages/DemoInvitePage.jsx';
              const h=React.createElement;export default function App(){{return h(BrowserRouter,null,h(Routes,null,
                h(Route,{{path:'/locker',element:h(Locker)}}),h(Route,{{path:'/demo/join',element:h(DemoInvitePage)}}),
                h(Route,{{path:'/dashboard',element:h('h1',null,'Demo dashboard')}})));}}
            ''')
        if path=='/src/contexts/AuthContext.jsx':return route.fulfill(content_type='application/javascript',body="export const useAuth=()=>({login:async(email,password)=>{window.loginEmail=email},logout:async()=>{},session:null,isLoading:false});")
        if path=='/src/sonar/lib/supabase.js':return route.fulfill(content_type='application/javascript',body="export const supabase={auth:{getSession:async()=>({data:{session:null}})}};")
        return route.continue_()
    page.route('**/*',intercept)
    page.goto(BASE+'/demo/join#token='+TOKEN)
    expect(page.get_by_role('heading',name='Create your profile')).to_be_visible()
    expect(page.get_by_label('Email')).to_have_value(EMAIL)
    page.get_by_label('Full name').fill('Fixture Rep')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.get_by_role('button',name='Continue').click()
    page.get_by_label('Create a password').fill('FixturePassword-123!')
    page.get_by_label('Confirm password').fill('FixturePassword-123!')
    page.get_by_role('button',name='Continue').click()
    expect(page.get_by_role('heading',name='Add a profile photo')).to_be_visible()
    expect(page.get_by_role('button',name='Open Nodemere')).to_be_disabled()
    if width == 1280:
        photo = io.BytesIO()
        Image.new('RGB',(200,200),'#56789a').save(photo,format='PNG')
        page.locator('input[type=file]').set_input_files({'name':'fixture.png','mimeType':'image/png','buffer':photo.getvalue()})
        expect(page.get_by_alt_text('Your profile')).to_be_visible()
    page.get_by_role('checkbox').check()
    page.get_by_role('button',name='Open Nodemere').click()
    expect(page.get_by_role('heading',name='Demo dashboard')).to_be_visible()
    assert actions[0][1]['email']==EMAIL
    assert bool(actions[0][1]['photo']) == (width == 1280)
    assert page.evaluate('window.loginEmail')==EMAIL
    page.goto(BASE+'/locker')
    expect(page.get_by_role('heading',name='Team',exact=True)).to_be_visible()
    expect(page.get_by_text('Demo Rep',exact=True)).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.get_by_role('button',name='Invite rep').click()
    page.get_by_label('Name or label (optional)').fill('New Rep')
    page.get_by_label('Email').fill('new@example.org')
    page.get_by_role('button',name='Create invitation').click()
    expect(page.get_by_label('Invitation link')).to_have_value(BASE+'/demo/join#token='+TOKEN)
    page.get_by_role('button',name='Close',exact=True).click()
    page.get_by_role('button',name='Revoke',exact=True).click()
    expect(page.get_by_text('Revoked',exact=True)).to_be_visible()
    page.get_by_role('button',name='Disable',exact=True).click()
    expect(page.get_by_text('Disabled',exact=True)).to_be_visible()
    page.get_by_role('button',name='Enable',exact=True).click()
    page.get_by_role('button',name='Reset password',exact=True).click()
    page.get_by_label('New password').fill('AnotherFixturePassword!')
    page.get_by_role('dialog').get_by_role('button',name='Reset password').click()
    expect(page.get_by_role('dialog')).to_have_count(0)
    assert actions[-1][0]=='password'
    role['value']='viewer'
    page.reload()
    expect(page.get_by_role('heading',name='Locker',exact=True)).to_be_visible()
    expect(page.get_by_role('heading',name='Team',exact=True)).to_have_count(0)
    assert not errors,errors
    print(f'PASS: {width}px invite onboarding, dashboard entry, Locker invite/revoke/access/reset and viewer isolation')
    page.close()

with sync_playwright() as playwright:
    browser=playwright.chromium.launch(headless=True, **({"executable_path":os.environ["LOCKER_TEST_CHROME"]} if os.getenv("LOCKER_TEST_CHROME") else {}))
    try:
        for width in (1280,390):check(browser,width)
    finally:browser.close()
