"""搜索查询模板引擎单元测试 (Phase H)"""

from __future__ import annotations

from src.pipeline.query_templates import (
    QueryTemplateConfig,
    SeedHotel,
    generate_all_queries,
    generate_discovery_queries,
    generate_hotel_queries,
)


class TestGenerateDiscoveryQueries:
    def test_generates_queries_per_district(self):
        queries = generate_discovery_queries("杭州", ["西湖区", "拱墅区"])
        assert len(queries) > 0
        assert all(q.template_type == "discovery" for q in queries)
        assert any("西湖区" in q.query for q in queries)
        assert any("拱墅区" in q.query for q in queries)

    def test_empty_districts(self):
        queries = generate_discovery_queries("杭州", [])
        assert queries == []


class TestGenerateHotelQueries:
    def test_generates_multi_type_queries(self):
        hotel = SeedHotel(name="全季酒店", city="杭州", district="西湖区")
        queries = generate_hotel_queries(hotel)
        types = {q.template_type for q in queries}
        assert "brand" in types
        assert "negative" in types
        assert "dimension" in types
        assert "scenario" in types

    def test_max_queries_limit(self):
        hotel = SeedHotel(name="全季酒店", city="杭州")
        config = QueryTemplateConfig(max_queries_per_hotel=3)
        queries = generate_hotel_queries(hotel, config)
        assert len(queries) <= 3

    def test_disable_types(self):
        hotel = SeedHotel(name="全季酒店", city="杭州")
        config = QueryTemplateConfig(
            enable_brand=False,
            enable_negative=False,
            enable_scenario=False,
        )
        queries = generate_hotel_queries(hotel, config)
        types = {q.template_type for q in queries}
        assert "brand" not in types
        assert "negative" not in types
        assert "scenario" not in types
        assert "dimension" in types

    def test_hotel_name_in_query(self):
        hotel = SeedHotel(name="亚朵酒店", city="杭州")
        queries = generate_hotel_queries(hotel)
        assert all("亚朵酒店" in q.query for q in queries)


class TestGenerateAllQueries:
    def test_combines_discovery_and_hotel(self):
        hotels = [
            SeedHotel(name="全季酒店", city="杭州", district="西湖区"),
            SeedHotel(name="亚朵酒店", city="杭州", district="拱墅区"),
        ]
        districts = {"杭州": ["西湖区", "拱墅区"]}
        queries = generate_all_queries(hotels, districts)
        types = {q.template_type for q in queries}
        assert "discovery" in types
        assert len(queries) > 10

    def test_no_discovery_without_districts(self):
        hotels = [SeedHotel(name="全季酒店", city="杭州")]
        queries = generate_all_queries(hotels, districts_by_city=None)
        types = {q.template_type for q in queries}
        assert "discovery" not in types
