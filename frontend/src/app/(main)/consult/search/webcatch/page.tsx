"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import chinaMapData from "./100000_full.json";
import { getFeishuMappings, getFeishuTableRecords } from "@/lib/api/consult";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";

type ProvinceData = {
  name: string;
  value: number;
  mappingId?: number;
};

type FeishuMapping = {
  province_name: string;
  id: number;
  total: number | string;
};

type FeishuRecord = {
  id?: string;
  record_id?: string;
  fields: Record<string, string>;
};

type GeoJSONFeature = {
  properties: {
    name: string;
  };
};

type GeoJSONData = {
  features: GeoJSONFeature[];
};

type MappingsApiResponse = {
  success: boolean;
  mappings?: FeishuMapping[];
};

type TableRecordsApiResponse = {
  success: boolean;
  table_records?: {
    items?: FeishuRecord[];
  };
};

interface EChartClickParams {
  componentType: string;
  name: string;
  data?: ProvinceData;
}

export default function WebCatchPage() {
  const chartRef = useRef<HTMLDivElement>(null);
  const chartInstance = useRef<echarts.ECharts | null>(null);
  const [selectedProvince, setSelectedProvince] = useState("");
  const [selectedProvinceId, setSelectedProvinceId] = useState(0);
  const [modalVisible, setModalVisible] = useState(false);
  const [loading, setLoading] = useState(true);
  const [tableRecords, setTableRecords] = useState<FeishuRecord[]>([]);
  const [recordsLoading, setRecordsLoading] = useState(false);
  const [searchTitle, setSearchTitle] = useState("");
  const [searchDateStart, setSearchDateStart] = useState("");
  const [searchDateEnd, setSearchDateEnd] = useState("");

  useEffect(() => {
    if (!chartRef.current) return;

    const initChart = (
      mapData: GeoJSONData,
      mappingsData: MappingsApiResponse | FeishuMapping[] = []
    ) => {
      if (!mapData) return;

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      echarts.registerMap("china", mapData as any);

      if (!chartInstance.current) {
        chartInstance.current = echarts.init(chartRef.current!);
      }

      const mapProvinceNames: string[] = [];
      if (mapData?.features) {
        mapData.features.forEach((feature: GeoJSONFeature) => {
          if (feature.properties?.name) {
            mapProvinceNames.push(feature.properties.name);
          }
        });
      }

      const matchProvinceName = (apiName: string): string | null => {
        if (mapProvinceNames.includes(apiName)) return apiName;
        const matched = mapProvinceNames.find(
          (n) => n.includes(apiName) || apiName.includes(n)
        );
        return matched || null;
      };

      const idMap: Record<string, number> = {};
      const mapDataArray: ProvinceData[] = [];

      const mappings =
        mappingsData &&
        typeof mappingsData === "object" &&
        "mappings" in mappingsData
          ? mappingsData.mappings
          : Array.isArray(mappingsData)
            ? mappingsData
            : [];

      if (Array.isArray(mappings) && mappings.length > 0) {
        mappings.forEach((item: FeishuMapping) => {
          const apiProvinceName = item.province_name;
          const id = item.id;
          const total = Number(item.total) || 0;
          if (apiProvinceName && id) {
            const mapProvinceName = matchProvinceName(apiProvinceName);
            if (mapProvinceName) {
              idMap[mapProvinceName] = id;
              mapDataArray.push({
                name: mapProvinceName,
                value: total,
                mappingId: id,
              });
            }
          }
        });
      }

      mapProvinceNames.forEach((province) => {
        if (!idMap[province]) {
          mapDataArray.push({ name: province, value: 0, mappingId: 0 });
        }
      });

      const option: echarts.EChartsOption = {
        tooltip: {
          trigger: "item",
          formatter: (params: unknown) => {
            const p = params as EChartClickParams;
            const name = p.name;
            const total = p.data?.value || 0;
            const id = p.data?.mappingId || 0;
            if (total > 0) {
              return `${name}<br/>数量: ${total}${id ? `<br/>ID: ${id}` : ""}<br/>点击查看详情`;
            }
            return `${name}<br/>暂无数据`;
          },
        },
        visualMap: {
          min: 0,
          max: 100,
          left: "left",
          top: "bottom",
          text: ["高", "低"],
          calculable: true,
          inRange: {
            color: [
              "#ffebee",
              "#ffcdd2",
              "#ef9a9a",
              "#e57373",
              "#ef5350",
              "#f44336",
              "#e53935",
              "#d32f2f",
              "#c62828",
              "#b71c1c",
            ],
          },
        },
        series: [
          {
            name: "省份",
            type: "map",
            map: "china",
            roam: true,
            zoom: 1.2,
            layoutCenter: ["50%", "70%"],
            layoutSize: "115%",
            label: {
              show: true,
              fontSize: 12,
              fontWeight: 600,
            },
            emphasis: {
              label: { show: true, fontSize: 14, fontWeight: "bold" },
              itemStyle: { areaColor: "#ff6b6b" },
            },
            data: mapDataArray,
          },
        ],
      };

      chartInstance.current.setOption(option);

      chartInstance.current.off("click");
      chartInstance.current.on("click", (params: unknown) => {
        const p = params as EChartClickParams;
        if (p.componentType === "series") {
          const name = p.name;
          const id = p.data?.mappingId || 0;
          setSelectedProvince(name);
          setSelectedProvinceId(id);
          setModalVisible(true);
        }
      });
    };

    const handleResize = () => chartInstance.current?.resize();
    window.addEventListener("resize", handleResize);

    const loadData = async () => {
      try {
        setLoading(true);
        const mappingsData = await getFeishuMappings("十五五规划新闻");
        initChart(
          chinaMapData as unknown as GeoJSONData,
          mappingsData as MappingsApiResponse
        );
      } catch {
        initChart(chinaMapData as unknown as GeoJSONData, []);
      } finally {
        setLoading(false);
      }
    };

    loadData();

    return () => {
      window.removeEventListener("resize", handleResize);
      if (chartInstance.current) {
        chartInstance.current.dispose();
        chartInstance.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const fetchTableRecords = async () => {
      if (modalVisible && selectedProvinceId > 0) {
        setRecordsLoading(true);
        try {
          const result = (await getFeishuTableRecords(
            selectedProvinceId
          )) as TableRecordsApiResponse;
          if (
            result &&
            result.success &&
            result.table_records &&
            result.table_records.items
          ) {
            setTableRecords(result.table_records.items);
          } else {
            setTableRecords([]);
          }
        } catch {
          toast.error("获取数据失败");
          setTableRecords([]);
        } finally {
          setRecordsLoading(false);
        }
      } else {
        setTableRecords([]);
      }
    };

    if (!modalVisible) {
      setSearchTitle("");
      setSearchDateStart("");
      setSearchDateEnd("");
    }

    fetchTableRecords();
  }, [modalVisible, selectedProvinceId]);

  const searchDateRange = useMemo((): [string, string] | null => {
    if (searchDateStart && searchDateEnd) {
      return [searchDateStart, searchDateEnd];
    }
    return null;
  }, [searchDateStart, searchDateEnd]);

  const filteredRecords = useMemo(() => {
    return tableRecords.filter((item: FeishuRecord) => {
      const fields = item.fields || {};
      const title = (fields["题目"] || fields["标题"] || "").toLowerCase();
      const time = fields["时间"] || "";

      const matchTitle =
        !searchTitle.trim() ||
        title.includes(searchTitle.trim().toLowerCase());

      let matchDate = true;
      if (searchDateRange) {
        const [startStr, endStr] = searchDateRange;
        if (startStr && endStr && time) {
          const recordDate = new Date(time);
          const startDate = new Date(startStr);
          const endDate = new Date(endStr);
          matchDate =
            !isNaN(recordDate.getTime()) &&
            recordDate >= startDate &&
            recordDate <= endDate;
        }
      }

      return matchTitle && matchDate;
    });
  }, [tableRecords, searchTitle, searchDateRange]);

  const handleCardClick = (link: string) => {
    if (link) window.open(link, "_blank");
  };

  return (
    <div className="flex h-full flex-col p-5">
      <h2 className="mb-5 shrink-0 text-2xl font-bold text-foreground">
        十五五规划 - 新闻热点地图
      </h2>

      {loading && (
        <div className="py-12 text-center text-muted-foreground">
          正在加载数据...
        </div>
      )}

      <div
        ref={chartRef}
        className="min-h-0 flex-1 rounded border"
      />

      <Dialog open={modalVisible} onOpenChange={setModalVisible}>
        <DialogContent className="max-w-[90%] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {selectedProvince} - 十五五政府新闻
            </DialogTitle>
          </DialogHeader>

          <div className="py-4">
            <div className="mb-4 flex flex-wrap gap-3">
              <Input
                placeholder="请输入标题关键词"
                value={searchTitle}
                onChange={(e) => setSearchTitle(e.target.value)}
                className="flex-1 min-w-[200px]"
              />
              <div className="flex items-center gap-2">
                <Input
                  type="date"
                  value={searchDateStart}
                  onChange={(e) => setSearchDateStart(e.target.value)}
                />
                <span className="text-muted-foreground">-</span>
                <Input
                  type="date"
                  value={searchDateEnd}
                  onChange={(e) => setSearchDateEnd(e.target.value)}
                />
              </div>
            </div>

            {recordsLoading ? (
              <div className="py-12 text-center text-muted-foreground">
                加载中...
              </div>
            ) : filteredRecords.length > 0 ? (
              <div className="flex flex-wrap gap-4">
                {filteredRecords.map((item: FeishuRecord, index: number) => {
                  const fields = item.fields || {};
                  const title =
                    fields["题目"] || fields["标题"] || "无标题";
                  const time = fields["时间"] || "";
                  const content = fields["内容"] || "";
                  const link = fields["链接"] || "";

                  return (
                    <Card
                      key={item.id || item.record_id || index}
                      className={
                        "w-[calc(20%-13px)] min-w-[200px] max-[1400px]:w-[calc(25%-12px)] max-[1000px]:w-[calc(33.333%-11px)] max-[700px]:w-[calc(50%-8px)]" +
                        (link
                          ? " cursor-pointer transition-shadow hover:shadow-md"
                          : "")
                      }
                      onClick={() => handleCardClick(link)}
                    >
                      <CardHeader className="pb-2">
                        <CardTitle className="line-clamp-2 text-sm font-medium">
                          {title}
                        </CardTitle>
                      </CardHeader>
                      <CardContent>
                        {content && (
                          <p className="mb-3 line-clamp-4 text-sm text-muted-foreground">
                            {content}
                          </p>
                        )}
                        {link && (
                          <a
                            href={link}
                            target="_blank"
                            rel="noopener noreferrer"
                            onClick={(e) => e.stopPropagation()}
                            className="text-sm text-blue-500 hover:text-blue-700"
                          >
                            查看详情 &rarr;
                          </a>
                        )}
                        {time && (
                          <p className="mt-3 border-t pt-3 text-xs text-muted-foreground">
                            {time}
                          </p>
                        )}
                      </CardContent>
                    </Card>
                  );
                })}
              </div>
            ) : (
              <div className="py-12 text-center text-muted-foreground">
                {selectedProvinceId > 0
                  ? "暂无匹配数据"
                  : "该省份暂未抓取到相关新闻"}
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
