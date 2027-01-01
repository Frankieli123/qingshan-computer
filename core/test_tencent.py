"""Synthetic Tencent CLI protocol fixtures. No clients, accounts or network."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import qs_tencent as q

SECRET="fixture-never-return"
BASE=dict(type='tencent',label='demo',region='ap-shanghai',instance='',profile='local-test')
IDS=dict(zoneId='zone-space',projectId='makers-demo')
DNS=dict(domain='example.com',host='www',type='A')
OLD='192.0.2.10'
NEW='192.0.2.11'

class Cloud:
    def __init__(self):
        self.calls=[]
        self.mutations=[]
        self.empty=False
        self.modified=False
        self.timeout=False
        self.wrap=True

    def __call__(self,exe,argv):
        assert exe=='tccli' and len(argv)%2==0
        svc,act=argv[:2]
        fields=dict(zip(argv[2::2],argv[3::2]))
        assert len(fields)==len(argv[2:])//2
        assert fields.pop('--profile')==BASE['profile']
        assert fields.pop('--version')==q.VERSIONS[svc]
        assert fields.pop('--output')=='json'
        data={k[2:]:(json.loads(v) if v.startswith('[') else v) for k,v in fields.items()}
        if svc in ['cvm','lighthouse','cdb','postgres','makers']:
            assert data.pop('region')==BASE['region']
        self.calls.append((svc,act,data))
        r=dict(RequestId='request-demo',PrivateField=SECRET)
        if act=='DescribeInstances':
            r['InstanceSet']=[dict(InstanceId='ins-demo',InstanceState=self.state,LoginSettings=SECRET)]
        elif act=='DescribeDBInstances':
            if svc=='cdb':
                r['Items']=[dict(InstanceId='db-demo',InstanceName='old',Private=SECRET)]
            else:
                r['DBInstanceSet']=[dict(DBInstanceId='db-demo',DBInstanceName='old',Private=SECRET)]
        elif act in ('DescribeBaseBackups','DescribeBackups'):
            r['Items' if svc=='cdb' else 'BaseBackupSet']=[dict(Status='DONE',InternetUrl=SECRET)]
        elif act=='DescribeCertificates':
            r['Certificates']=[dict(CertificateId='cert-id',Alias='',CertificatePem=SECRET)]
        elif act=='DescribeDomains':
            r['Domains']=[dict(Domain='www.example.com',Origin=SECRET)]
        elif act=='DescribePurgeTasks':
            r['PurgeLogs']=[dict(TaskId='demo',Status='done',Url=SECRET)]
        elif act=='DescribeDomainList':
            r['DomainList']=[dict(Name='example.com',Owner=SECRET)]
        elif act=='DescribeRecordList':
            r['RecordList']=[] if self.empty else [dict(RecordId=42,Name='www',Type='A',Line='默认',TTL=600,Status='ENABLE',Value=OLD)]
        elif act=='DescribeZones':
            pages=any(x.get('Values')==['pages'] for x in data.get('Filters',[]))
            r['Zones']=[dict(ZoneId='zone-space' if pages else 'zone-dns',Type='pages' if pages else 'full',
                             ZoneName='example.com',Tags=SECRET)]
        elif act=='DescribeDnsRecords':
            r['DnsRecords']=[] if self.empty else [dict(RecordId='record-demo',Name='www.example.com',Content=OLD,Type='A')]
        elif act=='DescribeAccelerationDomains':
            r['AccelerationDomains']=[dict(DomainName='www.example.com',OriginDetail=SECRET)]
        elif act=='DescribeProjects':
            r['Projects']=[dict(ZoneId='zone-space', ProjectId='makers-demo', Provider='Github', RepoName='sample',
                    RepoOwner='owner',RepoBranch='main',EnvVars=SECRET,Deployment={'BuildCmd':SECRET},ModifiedOn=str(self.modified))]
        elif act=='DescribeZoneCustomDomains':
            r['PagesDomains']=[] if self.empty else [dict(Domain='www.example.com',OwnershipVerification={
                'DnsVerification':dict(RecordType='TXT',RecordValue=SECRET)})]
        elif act=='DescribeEnvironments':
            r['Environments']=[dict(Slug='Production',Branches=['main'],AutoDeploy=True,EnvVars=SECRET)]
        elif act=='DescribeDeployments':
            r['Deployments']=[dict(DeploymentId='dep-test',MetaData=SECRET)]
        else:
            self.mutations.append((svc,act,data))
            if self.timeout:
                raise TimeoutError(SECRET)
            if act=='PurgeUrlsCache':
                r.update(TaskId='demo')
            elif act=='CreateDeployment':
                r.update(DeploymentId='dpl-test')
        return json.dumps(dict(Response=r) if self.wrap else r)

class TencentTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir=Path(td.name).resolve()
        self.row=dict(BASE,_receipts=str(self.dir))
        self.cloud=Cloud()
        self.cloud.state='RUNNING'
        self.seen=set()

    def call(self,name,**args):
        n=len(self.cloud.mutations)
        result=q.invoke(self.row,name,args,self.cloud)
        self.seen.add(name)
        self.assertTrue(result['ok'])
        self.assertNotIn(SECRET,json.dumps(result))
        self.assertEqual(len(self.cloud.mutations)-n,int(name in q.WRITES))
        if name in q.WRITES:
            self.assertFalse(result['completed'])
            self.assertEqual(result['status'],'submitted')
            status=self.call('tencent_change_status',ticket=result['ticket'])
            self.assertEqual(status['name'],name)
        return result

    def test_all_39(self):
        self.assertEqual(len(q.NAMES),39)
        self.assertEqual(len(q.WRITES),16)
        self.assertEqual(set(t['name'] for t in q.tools()),q.NAMES)
        self.call('tencent_connection')
        for service in ('cvm','lighthouse'):
            self.cloud.state='RUNNING'
            self.call(service+'_instances')
            self.call(service+'_reboot',instanceId='ins-demo',region=BASE['region'])
            self.assertEqual(self.cloud.mutations[-1][2],dict(InstanceIds=['ins-demo'],StopType='SOFT'))
            self.cloud.state='STOPPED'
            self.call(service+'_start',instanceId='ins-demo',region=BASE['region'])
        for db in ('mysql','postgres'):
            self.call(db+'_instances')
            self.call(db+'_backups',instanceId='db-demo',**{'from':'2026-12-01 00:00:00'})
            self.assertIn('MinFinishTime' if db=='postgres' else 'MinStartTime',self.cloud.calls[-1][2])
            self.call(db+'_rename_instance',region=BASE['region'],instanceId='db-demo',expectedName='old',newName='new')
        self.call('ssl_certificates',expiringOnly=True)
        self.call('ssl_set_alias',certificateId='cert-id',expectedAlias='',newAlias='new')
        self.call('cdn_domains')
        self.call('cdn_purge_urls',urls=['https://www.example.com/test'])
        self.call('cdn_purge_status',taskId='demo')
        self.call('edgeone_zones')
        self.call('edgeone_dns_zones')
        self.call('edgeone_acceleration_domains',zoneId='zone-dns')
        self.call('dnspod_domains')
        for family in ('dnspod','edgeone'):
            row=DNS if family=='dnspod' else dict(DNS,zoneId='zone-dns')
            self.cloud.empty=False
            self.call(family+'_records',**row)
            mut=dict(row,recordId=42 if family=='dnspod' else 'record-demo',expectedValue=OLD)
            self.call(family+'_change_value',value=NEW,**mut)
            args=self.cloud.mutations[-1][2]
            if family=='dnspod':
                self.assertEqual(args['TTL'],'600')
                self.assertEqual(args['RecordLine'],'默认')
            else:
                self.assertEqual(args['DnsRecords'],[dict(RecordId='record-demo',Content=NEW)])
            self.call(family+'_delete_record',**mut)
            self.cloud.empty=True
            self.call(family+'_create_record',value=NEW,**row)
        self.cloud.wrap=False
        self.call('pages_workspaces')
        self.assertEqual(self.cloud.calls[-1][2]['Filters'],[dict(Name='zone-type',Values=['pages'])])
        self.call('pages_projects',zoneId='zone-space',page=2,limit=30)
        self.assertEqual(self.cloud.calls[-1][2]['Offset'],'2')
        self.call('pages_environments',**IDS)
        self.call('pages_deployments',**IDS)
        self.cloud.empty=False
        found=self.call('pages_domains',**IDS)
        self.assertEqual(found['items'][0]['site']['ZoneId'],'zone-dns')
        self.cloud.empty=True
        self.call('pages_bind_domain',domain='www.example.com',environment='Production',**IDS)
        source=self.call('pages_git_source',**IDS)
        self.call('pages_deploy_git',branch='main',environment='Production',sourceRevision=source['sourceRevision'],**IDS)
        self.assertEqual(q.NAMES,self.seen)
        self.assertEqual(len(self.cloud.mutations),16)
        self.assertEqual(len(list(self.dir.glob("tc-*.json"))),17)
        self.assertIn("lastVerifiedAt",self.call("tencent_connection"))
        for path in self.dir.glob("tc-*.json"):
            self.assertEqual(set(json.loads(path.read_text())),{'name','timestamp','status'})

    def test_conflicts_and_invalid_input(self):
        source=self.call('pages_git_source',**IDS)['sourceRevision']
        self.cloud.modified=True
        for name,args in [
            ('dnspod_delete_record',dict(DNS,recordId=42,expectedValue=NEW)),
            ('dnspod_create_record',dict(DNS,value=NEW)), ('edgeone_delete_record',dict(DNS,zoneId='zone-else',recordId='record-demo',expectedValue=OLD)),
            ('cdn_purge_urls',dict(urls=['https://www.example.com/x?secret=do-not-send'])),
            ('cdn_purge_urls',dict(urls=['https://www.example.com/x','https://different.example.com/y'])),
            ('ssl_set_alias',dict(certificateId='cert-id',expectedAlias='stale',newAlias='new')),
            ('mysql_rename_instance',dict(instanceId='db-demo',region='ap-shanghai',expectedName='stale',newName='new')),
            ('cvm_start',dict(instanceId='ins-demo',region='ap-shanghai')),
            ('cvm_instances',dict(limit=True)), ('cvm_instances',dict(region='--endpoint')), ('cvm_instances',dict(extra='anything')),
            ('pages_deploy_git',dict(IDS,branch='main',environment='Production',sourceRevision=source)),
            ('tencent_change_status',dict(ticket='../invalid')), ('unknown',{})]:
            with self.subTest(tool=name),self.assertRaises(ValueError):
                self.call(name,**args)
        self.assertFalse(self.cloud.mutations)

    def test_unknown_receipt_and_isolation(self):
        self.cloud.timeout=True
        with self.assertRaises(ValueError) as exc:
            self.call('cvm_reboot',region=BASE['region'],instanceId='ins-demo')
        self.assertNotIn(SECRET,str(exc.exception))
        ticket=str(exc.exception).split()[-1]
        self.assertEqual(self.call("tencent_change_status",ticket=ticket)['status'],'unknown')
        self.row['profile']='another'
        with self.assertRaises(ValueError):
            self.call("tencent_change_status",ticket=ticket)
        self.assertEqual(len(self.cloud.mutations),1)

if __name__=='__main__':
    unittest.main()
