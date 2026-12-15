import unittest
from guardian import compare, normalize, has_cycle, digest


def snap(sims=('1','2','3'), relations=(), lineage='test'):
    return dict(schema=1, lineage=lineage, sims=list(sims), relations=[dict(kind=k,a=a,b=b) for k,a,b in relations])


class GuardianTests(unittest.TestCase):
    def test_missing_parent(self):
        r=compare(snap(relations=[('parent','1','3')]),snap())
        self.assertEqual(r['issues'][0]['code'],'historical_parent_missing')
        self.assertFalse(r['repair_allowed'])
    def test_purged_ancestor(self):
        r=compare(snap(relations=[('parent','1','3')]),snap(sims=('2','3')))
        self.assertEqual(r['missing_sim_ids'],['1'])
        self.assertEqual(r['issues'][0]['status'],'archive_only')
    def test_no_inferred_marriage(self):
        r=compare(snap(),snap(relations=[('parent','1','3'),('parent','2','3')]))
        self.assertEqual(r['issues'],[])
    def test_divorce_not_restored(self):
        r=compare(snap(relations=[('married','1','2')]),snap(relations=[('divorced','2','1')]))
        self.assertEqual(r['issues'][0]['code'],'historical_union_changed')
        self.assertFalse(r['repair_allowed'])
    def test_widow_not_restored(self):
        r=compare(snap(relations=[('married','1','2')]),snap(relations=[('widowed','2','1')]))
        self.assertEqual(r['issues'][0]['code'],'historical_union_changed')
    def test_union_symmetry(self):
        self.assertEqual(normalize(snap(relations=[('married','2','1')])),normalize(snap(relations=[('married','1','2')])))
    def test_cycle(self):
        self.assertTrue(has_cycle({('parent','1','2'),('parent','2','1')}))
    def test_restore_cycle(self):
        r=compare(snap(relations=[('parent','1','2')]),snap(relations=[('parent','2','1')]))
        self.assertFalse(r['ancestry_cycle_current'])
        self.assertTrue(r['ancestry_cycle_if_all_historical_parents_restored'])
    def test_other_save(self):
        with self.assertRaises(ValueError): compare(snap(),snap(lineage='other'))
    def test_self_relation(self):
        with self.assertRaises(ValueError): normalize(snap(relations=[('parent','1','1')]))
    def test_large_id(self):
        self.assertEqual(normalize(snap(sims=('18446744073709551615',)))['sims'],['18446744073709551615'])
    def test_bad_ids(self):
        for v in ['01','0','18446744073709551616',1,'-1']:
            with self.assertRaises(ValueError): normalize(snap(sims=(v,)))
    def test_deduplication(self):
        a=snap(relations=[('married','1','2'),('married','2','1')])
        self.assertEqual(len(normalize(a)['relations']),1)
    def test_digest_stable(self):
        self.assertEqual(digest(normalize(snap(sims=('3','1','2')))),digest(normalize(snap())))
    def test_conflicting_union(self):
        r=compare(snap(),snap(relations=[('married','1','2'),('widowed','1','2')]))
        self.assertEqual(r['issues'][0]['code'],'inconsistent_union_state')
    def test_deep_tree(self):
        self.assertFalse(has_cycle({('parent',str(i),str(i+1)) for i in range(1,10001)}))
    def test_unknown_schema(self):
        a=snap(); a['schema']=2
        with self.assertRaises(ValueError): normalize(a)
    def test_dangling_relation(self):
        r=compare(snap(),snap(relations=[('parent','1','4')]))
        self.assertEqual(r['issues'][0]['code'],'endpoint_not_in_snapshot')


if __name__ == '__main__':
    unittest.main()
