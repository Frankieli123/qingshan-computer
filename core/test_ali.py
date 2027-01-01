"""Test the proxy on scripted responses. No network, CLI or live account needed."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import qs_ali as a

URL='http://127.0.0.1:8088/accounts/123456789/id/demo_core-01/mcp'
ROW=dict(type='ali',label='示例',profile='work',region='cn-hangzhou',instance='i-example',endpoint=URL)
API=dict(product='Ecs',apiName='DescribeInstances',apiVersion='2014-05-26')
SAMPLES={
    'listproducts':{}, 'searchapis':{'prompt':'查询实例'}, 'listapis':dict(product='Ecs'),
    'getapidefinition':API,'listproductregions':dict(product='Ecs'),'generateclicommand':API,
    'searchdocuments':dict(query='ECS'), 'getdocument':dict(doc_id=20),
    'getdocumenttree':dict(product='ecs',depth=2),'grepdocuments':dict(product='ecs',pattern='云服务器'),
    'callcli':dict(command='aliyun ecs DescribeInstances --region cn-hangzhou'),
    'runscript':dict(script='result = 1'),'gettask':dict(processID='sample-task'),
    'runiac':dict(action='plan',code='output "hello" { value = 1 }'),
    'getpresignedurl':dict(requests=[dict(operation='upload')])
}

def fail(*_):
    raise AssertionError('must not run a local command')

def schemas():
    return [dict(name=a.NAMES[t['name']],inputSchema=t['inputSchema']) for t in a.tools() if t['name'] in a.NAMES]

class Response(io.BytesIO):
    def __init__(self,body=b'',status=200,media='application/json',sid='session-abc'):
        super().__init__(body)
        self.status=status
        self.headers={'content-type':media,'mcp-session-id':sid}
    def getheader(self,key,default=None):
        return self.headers.get(key.lower(),default)

def rpc(ident,result,sse=False):
    body=json.dumps({'jsonrpc':'2.0','id':ident,'result':result}).encode()
    if sse:
        data=b': ping\r\n\r\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n'
        data+=b'event: message\r\ndata: '+body+b'\r\n\r\n'
        return Response(data,media='text/event-stream; charset=utf-8')
    return Response(body)

class ProxyTests(unittest.TestCase):
    def setUp(self):
        patcher=patch.object(a.http.client,'HTTPConnection')
        self.sock=patcher.start()
        self.addCleanup(patcher.stop)
        self.conn=self.sock.return_value

    def prepare(self,last,offered=None,split=False):
        self.sock.reset_mock()
        replies=[rpc(1,{'protocolVersion':a.VERSIONS[0]}),Response(status=202)]
        listed=schemas() if offered is None else offered
        if split:
            replies.extend([rpc(2,{'tools':listed[:4],'nextCursor':'next'}),rpc(3,{'tools':listed[4:]})])
        else:
            replies.append(rpc(2,{'tools':listed}))
        self.conn.getresponse.side_effect=replies+[last]

    def invoke(self,name='listproducts',args=None):
        return a.invoke(ROW,a.PREFIX+name,SAMPLES[name] if args is None else args,fail)

    def test_catalog_and_exact_commands(self):
        self.assertEqual(set(a.NAMES),{a.PREFIX+n for n in SAMPLES})
        self.assertEqual(len(a.tools()),16)
        self.assertEqual(len(a.tools(dict(endpoint=URL))),15)
        self.assertEqual(len(a.SENSITIVE),5)
        self.assertEqual(len(a.tools(dict(instance='i-sample'))),1)
        for n in SAMPLES:
            with self.subTest(n):
                self.prepare(rpc(10,{'content':[{'type':'text','text':'{"state":"ok"}'}]},sse=True),split=True)
                result=self.invoke(n)
                self.assertTrue(result['ok'])
                if n=='getpresignedurl':
                    self.assertTrue(result['redacted'])
                else:
                    self.assertEqual(result['result'],{'state':'ok'})
                self.assertEqual(self.conn.close.call_count,5)
                for call in self.sock.call_args_list:
                    self.assertEqual(call.args,('127.0.0.1',8088))
                for i,call in enumerate(self.conn.request.call_args_list):
                    self.assertEqual(call.args,('POST','/accounts/123456789/id/demo_core-01/mcp'))
                    self.assertNotIn('Authorization',call.kwargs['headers'])
                    if i:
                        self.assertEqual(call.kwargs['headers']['Mcp-Session-Id'],'session-abc')
                        self.assertEqual(call.kwargs['headers']['MCP-Protocol-Version'],a.VERSIONS[0])
                payload=json.loads(self.conn.request.call_args.kwargs['body'])
                self.assertEqual(payload['params'],dict(name=a.NAMES[a.PREFIX+n],arguments=SAMPLES[n]))

    def test_endpoints(self):
        self.assertEqual(a.validate_endpoint(URL),URL)
        for u in (None,'',URL+'?',URL+'#',URL+'\n',URL+'?x=1',URL.replace('127.0.0.1','localhost'),
                  URL.replace('127.0.0.1','admin@127.0.0.1'),URL.replace('8088','80'),URL.replace('8088','65536'),
                  URL.replace('demo_core-01','..'),URL.replace('demo_core-01','%2e'),URL.replace('id/','custom/foo/id/')):
            with self.assertRaisesRegex(ValueError,'Core'):a.validate_endpoint(u)
        self.sock.assert_not_called()

    def test_param_limits(self):
        for name,args in [
            ('wrong',{}),('searchapis',{}),('listproducts',{'endpoint':URL}),
            ('callcli',dict(command='echo hello')),('callcli',dict(command='aliyun ecs DescribeInstances --profile other')),
            ('getdocument',dict(url='http://127.0.0.1:8080/')),('getdocument',{}),
            ('getdocumenttree',dict(depth=6)),('searchdocuments',dict(query='x',limit=True)),
            ('gettask',dict(processID='demo',waitTimeoutSeconds=31)),
            ('getpresignedurl',dict(requests=[dict(operation='download')])),
            ('getpresignedurl',dict(requests=[dict(expires_in=901)])),
            ('runiac',dict(action='apply',code='fixture')),('runiac',dict(presignToken='never')),
            ('runscript',dict(script='fixture',costManifest={'secret':'never'})),
            ('generateclicommand',dict(**API,jsonApiParameters='{"Password":"never"}'))]:
            with self.assertRaises(ValueError):self.invoke(name,args)
        self.sock.assert_not_called()

    def test_verify_offer(self):
        name=a.PREFIX+'listproducts'
        item=dict(name=a.NAMES[name],inputSchema=a.schema({'filter':a.STR}))
        for offered in [[],[item,item],[dict(item,inputSchema=None)],[dict(item,inputSchema=a.schema({'filter':a.BOOL}))],
                        [dict(item,inputSchema=a.schema({'filter':a.STR},'newField'))]]:
            self.prepare(None,offered)
            with self.assertRaisesRegex(ValueError,'工具或参数'):self.invoke('listproducts',{'filter':'Ecs'})
            self.assertEqual(self.conn.request.call_count,3)

    def test_auth_redirect_and_transient(self):
        for status,error in ((302,a.PROTOCOL),(401,a.AUTH),(403,a.DENIED),(502,a.PROTOCOL)):
            self.conn.getresponse.side_effect=[Response(b'not exposed',status)]
            with self.assertRaises(ValueError) as caught:self.invoke()
            self.assertEqual(str(caught.exception),error)
        self.prepare(TimeoutError('never leak'))
        with self.assertRaisesRegex(ValueError,'勿重复提交'):self.invoke('callcli')
        self.assertEqual(self.conn.request.call_count,4)

    def test_defensive_result(self):
        for response in [rpc(9,{}),Response(b'{'*10),Response(b'X'*(a.MAX+1)),Response(b'{}',media='text/html'),
                         rpc(10,dict(isError=True)),rpc(10,dict(structuredContent={'AccessKeySecret':'never'})),
                         rpc(10,dict(content=[dict(type='text',text='https://example.invalid/?Signature=never')]))]:
            self.prepare(response)
            with self.assertRaises(ValueError) as caught:self.invoke()
            self.assertNotIn('never',str(caught.exception))
        self.prepare(rpc(10,dict(structuredContent=dict(presignToken='never'))))
        self.assertNotIn('never',str(self.invoke('getpresignedurl')))
        self.prepare(rpc(10,dict(structuredContent=dict(state='pending'))))
        self.assertEqual(self.invoke('gettask')['result']['state'],'pending')

    def test_ecs(self):
        def cli(program,params):
            self.assertEqual(program,'aliyun')
            self.assertEqual(params[:4],['ecs','DescribeInstances','--profile','work'])
            self.assertEqual(json.loads(params[-1]),['i-example'])
            return json.dumps({'Instances':{'Instance':[{'Status':'Running','RegionId':'cn-hangzhou','InstanceId':'i-example','Name':'never'}]}})
        self.assertEqual(a.invoke(ROW,a.STATUS,{},cli),dict(ok=True,region='cn-hangzhou',state='Running'))
        with self.assertRaises(ValueError):a.invoke(dict(ROW,region='cn-shanghai'),a.STATUS,{},cli)
        with self.assertRaises(ValueError):a.invoke(dict(ROW,profile='--help'),a.STATUS,{},fail)
        self.sock.assert_not_called()

if __name__=='__main__':
    unittest.main()
