import csv
import unittest
from unittest.mock import patch

from test_acquisition_pool import AcquisitionPoolTests
from ai_ecosystem.calibration.fresh_trial_registration import history_hosts, register_fresh_trial, trial_selection
from ai_ecosystem.calibration.score_company_sample import sample_company_ids
from ai_ecosystem.discovery.discovery_utils import get_sample_domains


class FreshTrialTests(unittest.TestCase):
    def setUp(self):
        fixture = AcquisitionPoolTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f = fixture
        fixture.connection.execute('''INSERT OR IGNORE INTO domains(domain,is_excluded)
            SELECT DISTINCT normalized_domain,0 FROM firms WHERE normalized_domain IS NOT NULL''')
        fixture.connection.commit()
        fixture.create(size=100, pool='validation')

    def register(self, name='fresh', **kwargs):
        return register_fresh_trial(name, 20261119, database=self.f.db, root=self.f.root,
                                    development_directory=self.f.dev, **kwargs)

    def registries(self):
        return {t: [tuple(r) for r in self.f.connection.execute(f'SELECT * FROM {t} ORDER BY 1,2')]
                for t in ('sample_sets', 'sample_companies', 'sample_domains')}

    def test_dry_run_exact_registration_and_no_overwrite(self):
        before = self.registries()
        preview = self.register(dry_run=True)
        self.assertEqual(preview, self.register(dry_run=True))
        self.assertEqual(before, self.registries())
        self.assertFalse((self.f.root/'data/interim/calibration/acquisition_trials/fresh').exists())
        result = self.register()
        self.assertEqual(result['selection_sha256'], preview['selection_sha256'])
        with open(result['artifacts']+'/companies.csv') as stream:
            rows = list(csv.DictReader(stream))
        ids = {r['company_id'] for r in rows}
        domains = {r['normalized_domain'] for r in rows}
        self.assertEqual(len(ids), 100)
        self.assertEqual(len(domains), 100)
        self.assertEqual(ids, set(sample_company_ids(self.f.db, 'fresh')))
        self.assertEqual(domains, set(get_sample_domains(self.f.connection, 'fresh')))
        for table, old in before.items():
            self.assertEqual(old, [r for r in self.registries()[table] if r[0] != 'fresh'])
        with self.assertRaises(FileExistsError): self.register()

    def test_history_alias_and_raw_directory_exclusions(self):
        c = self.f.connection
        c.execute("INSERT INTO discovered_pages(domain,url,normalized_url) VALUES ('site1.at','https://site2.at/','https://site2.at/')")
        c.execute("INSERT INTO candidate_pages(domain,url,source_domain) VALUES ('site3.at','https://site4.at/','site5.at')")
        c.execute("INSERT INTO scraped_pages(domain,url,final_url) VALUES ('site6.at','https://site6.at/','https://site7.at/')")
        c.execute("INSERT INTO url_retention_audit(domain,decision) VALUES ('site8.at','discarded')")
        c.execute("INSERT INTO firm_urls(bvd_id,domain,normalized_url,is_primary) VALUES ('N0024','alias.at','https://alias.at',1)")
        (self.f.root/'data/raw/html/site9.at').mkdir(parents=True)
        c.commit()
        history, counts = history_hosts(c)
        self.assertEqual(history, {'site1.at', 'site2.at', 'site6.at', 'site7.at'})
        self.assertEqual(counts, {'domain_discovery_status': 0, 'discovered_pages': 2, 'scraped_pages': 2})
        result = self.register()
        domains = set(get_sample_domains(c, 'fresh'))
        self.assertFalse(domains & history)
        self.assertNotIn('site9.at', domains)
        self.assertNotIn('N0024', sample_company_ids(self.f.db, 'fresh'))
        self.assertEqual(result['history_unique_host_counts'], counts)

    def test_failed_attempt_without_discovered_urls_excludes_previously_eligible_domain(self):
        c = self.f.connection
        selected, before = trial_selection(c, self.f.root, self.f.dev, 20261119)
        domain = selected[0]['normalized_domain']
        c.execute(
            "INSERT INTO domain_discovery_status(domain,homepage_status) VALUES (?,'failed')",
            (domain,),
        )
        c.commit()
        self.assertEqual(c.execute('SELECT COUNT(*) FROM discovered_pages').fetchone()[0], 0)

        after = self.register()
        domains = get_sample_domains(c, 'fresh')
        self.assertEqual(len(domains), 100)
        self.assertNotIn(domain, domains)
        self.assertEqual(after['eligible_domains'], before['eligible_domains'] - 1)
        self.assertEqual(after['history_unique_host_counts']['domain_discovery_status'], 1)
        self.assertGreater(after['freshness_exclusion_reason_counts']['prior_discovery_or_acquisition'], 0)

    def test_capacity_and_transaction_rollback(self):
        before = self.registries()
        with patch('ai_ecosystem.calibration.fresh_trial_registration.get_sample_domains', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'rolled back'): self.register('rollback')
        self.assertEqual(before, self.registries())
        with self.assertRaises(FileExistsError): self.register('rollback')
        self.f.connection.execute('UPDATE domains SET is_excluded=1')
        self.f.connection.commit()
        with self.assertRaisesRegex(ValueError, 'Need 100'): self.register()
        self.assertEqual(before, self.registries())

    def test_requires_exact_size_and_distinct_valid_id(self):
        for size in (99, 101):
            with self.assertRaises(ValueError): self.register(target_size=size)
        with self.assertRaises(ValueError): self.register('../unsafe')
        with self.assertRaises(FileExistsError): self.register('validation')
