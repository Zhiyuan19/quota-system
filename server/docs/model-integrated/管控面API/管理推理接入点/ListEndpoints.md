获取推理接入点列表





## 调试
<APILink link="https://api.volcengine.com/api-explorer/?action=ListEndpoints&groupName=%E7%AE%A1%E7%90%86%E6%8E%A8%E7%90%86%E6%8E%A5%E5%85%A5%E7%82%B9%EF%BC%88Endpoint%EF%BC%89&serviceCode=ark&version=2024-01-01"></APILink>

## 请求参数

下表仅列出该接口特有的请求参数和部分公共参数。更多信息请见[公共参数](https://www.volcengine.com/docs/6369/67268)。



```mixin-react
const columns = [
  {
    width: '20%',
    title: '参数',
    dataIndex: 'Name',
    className: 'openapi-doc-parameter-table-name'
  },
  {
    width: 130,
    title: '类型',
    dataIndex: 'DataType',
    className: 'openapi-doc-parameter-table-type'
  },
  {
    width: 90,
    title: '是否必填',
    dataIndex: 'IsRequired',
    className: 'openapi-doc-parameter-table-required'
  },
  {
    width: '20%',
    title: '示例值',
    dataIndex: 'Example',
    className: 'openapi-doc-parameter-table-example'
  },
  {
    title: '描述',
    dataIndex: 'Description',
    className: 'openapi-doc-parameter-table-description'
  },
];

const data = [
  {
    rowKey: '->Action',
    Name: 'Action',
    DataType: 'String',
    IsRequired: '是',
    Example: <RenderMd content={"ListEndpoints"} />,
    Description: <RenderMd content={"要执行的操作，取值：ListEndpoints。"} />,
    children: [
    ]
  },
  {
    rowKey: '->Version',
    Name: 'Version',
    DataType: 'String',
    IsRequired: '是',
    Example: <RenderMd content={"2024-01-01"} />,
    Description: <RenderMd content={"API的版本，取值：2024-01-01。"} />,
    children: [
    ]
  },
  {
    rowKey: '->PageNumber',
    Name: 'PageNumber',
    DataType: 'Integer',
    IsRequired: '否',
    Example: <RenderMd content={"1"} />,
    Description: <RenderMd content={"分页查询时的起始页码，从 1 开始，默认为 1"} />,
    children: [
    ]
  },
  {
    rowKey: '->PageSize',
    Name: 'PageSize',
    DataType: 'Integer',
    IsRequired: '否',
    Example: <RenderMd content={"10"} />,
    Description: <RenderMd content={"分页查询时每页显示的记录数，取值：\n- 最小值：1\n- 最大值：100\n- 默认值：10"} />,
    children: [
    ]
  },
  {
    rowKey: '->ProjectName',
    Name: 'ProjectName',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"default"} />,
    Description: <RenderMd content={"- 资源所属的项目名称，默认值为`default`。\n- 若资源不在默认项目中，需填写正确的项目名称，获取项目名称，请查看[文档](https://www.volcengine.com/docs/82379/1359411#%E5%A6%82%E4%BD%95%E8%8E%B7%E5%8F%96%E9%A1%B9%E7%9B%AE%E5%90%8D%E7%A7%B0%EF%BC%88project-name%EF%BC%89%EF%BC%9F)。"} />,
    children: [
    ]
  },
  {
    rowKey: '->TagFilters',
    Name: 'TagFilters',
    DataType: 'Array of Object',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"基于绑定的标签的筛选条件"} />,
    children: [
        {
          rowKey: '->TagFilters->Key',
          Name: 'Key',
          DataType: 'String',
          IsRequired: '是',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"标签键"} />,
          children: [
          ]
        },
        {
          rowKey: '->TagFilters->Values',
          Name: 'Values',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"标签值"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: '->Filter',
    Name: 'Filter',
    DataType: 'Object',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"待查询接入点的筛选条件"} />,
    children: [
        {
          rowKey: '->Filter->EndpointModelTypes',
          Name: 'EndpointModelTypes',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"接入模型类型，模型广场上的基础模型或模型仓库中的定制模型"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->ModelVersions',
          Name: 'ModelVersions',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"模型版本"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->CustomModelIds',
          Name: 'CustomModelIds',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"定制模型的ID"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->FoundationModelName',
          Name: 'FoundationModelName',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"基础模型名称，模糊查询"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->Ids',
          Name: 'Ids',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"接入点的ID"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->Name',
          Name: 'Name',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"接入点名称，模糊查询"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->Statuses',
          Name: 'Statuses',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"接入点状态。\n- Running：运行中的接入点\n- Stopped：停止的接入点\n- Abnormal：异常的接入点\n- Scheduling：调度中的接入点，往往在提交创建接入点任务后，接入点运行前。"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->ServiceInfoIds',
          Name: 'ServiceInfoIds',
          DataType: 'Array of String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"mlp服务Id列表"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->ModelOrServiceName',
          Name: 'ModelOrServiceName',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"方舟模型名称或mlp服务名称"} />,
          children: [
          ]
        },
        {
          rowKey: '->Filter->Domain',
          Name: 'Domain',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={"Ark"} />,
          Description: <RenderMd content={"接入点的类型。取值： - Ark:方舟接入点，- Mlp: mlp接入点。为空默认表示查询所有类型的接入点"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: '->SortBy',
    Name: 'SortBy',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"CreateTime"} />,
    Description: <RenderMd content={"SortBy"} />,
    children: [
    ]
  },
  {
    rowKey: '->SortOrder',
    Name: 'SortOrder',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"Asc"} />,
    Description: <RenderMd content={"指定排序顺序。 可指定值:\n- Asc： 升序排列\n- Desc：降序排列"} />,
    children: [
    ]
  },

];

return (<Table
  rowKey="rowKey"
  className="openapi-doc-parameter-table"
  columns={columns}
  data={data}
  border={ { cell: true, wrapper: true } }
  scroll={ { x: "auto" } }
  pagination={false}
/>);
```

## 返回参数


下表仅列出本接口特有的返回参数。更多信息请参见[返回结构](https://www.volcengine.com/docs/6369/80336)。


```mixin-react
const columns = [
  {
    width: '25%',
    title: '参数',
    dataIndex: 'Name',
    className: 'openapi-doc-parameter-table-name',
  },
  {
    width: 130,
    title: '类型',
    dataIndex: 'DataType',
    className: 'openapi-doc-parameter-table-type'
  },
  {
    width: '25%',
    title: '示例值',
    dataIndex: 'Example',
    className: 'openapi-doc-parameter-table-example'
  },
  {
    title: '描述',
    dataIndex: 'Description',
    className: 'openapi-doc-parameter-table-description'
  },
];

const data = [
  {
    rowKey: "->TotalCount",
    Name: "TotalCount",
    DataType: "Integer",
    Example: <RenderMd content={"100"} />,
    Description: <RenderMd content={"总接入点数"} />,
    children: [
    ]
  },
  {
    rowKey: "->PageNumber",
    Name: "PageNumber",
    DataType: "Integer",
    Example: <RenderMd content={"1"} />,
    Description: <RenderMd content={"分页查询时的起始页码，从 1 开始，默认为 1"} />,
    children: [
    ]
  },
  {
    rowKey: "->PageSize",
    Name: "PageSize",
    DataType: "Integer",
    Example: <RenderMd content={"10"} />,
    Description: <RenderMd content={"分页查询时每页显示的记录数，取值：\n- 最小值：1\n- 最大值：100\n- 默认值：10"} />,
    children: [
    ]
  },
  {
    rowKey: "->Items",
    Name: "Items",
    DataType: "Array of Object",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点信息"} />,
    children: [
        {
          rowKey: "->Items->RollingId",
          Name: "RollingId",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点切换的Id"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->SupportRolling",
          Name: "SupportRolling",
          DataType: "Boolean",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"是否支持接入点切换模型版本"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->Id",
          Name: "Id",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点的ID"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->Name",
          Name: "Name",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点名称"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->StatusReason",
          Name: "StatusReason",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"状态附加说明信息"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->RateLimit",
          Name: "RateLimit",
          DataType: "Object",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点限流"} />,
          children: [
            {
              rowKey: "->Items->RateLimit->Tpm",
              Name: "Tpm",
              DataType: 'Integer',
              Example: <RenderMd content={"\\-"} />,
              Description: <RenderMd content={"Tokens Per Minute，每分钟请求 token 数"} />,
              children: [
              ]
            },
            {
              rowKey: "->Items->RateLimit->Rpm",
              Name: "Rpm",
              DataType: 'Integer',
              Example: <RenderMd content={"\\-"} />,
              Description: <RenderMd content={"Requests Per Minute，每分钟请求数"} />,
              children: [
              ]
            },
          ]
        },
        {
          rowKey: "->Items->CreateTime",
          Name: "CreateTime",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点创建时间，RFC3339格式"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->UpdateTime",
          Name: "UpdateTime",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点更新时间，RFC3339格式"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->Status",
          Name: "Status",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点状态"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->ModelUnitId",
          Name: "ModelUnitId",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"模型单元"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->EndpointModelType",
          Name: "EndpointModelType",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点模型类型。取值: - FoundationModel： 基础模型 - CustomModel：定制模型"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->ModelReference",
          Name: "ModelReference",
          DataType: "Object",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点接入模型"} />,
          children: [
            {
              rowKey: "->Items->ModelReference->CustomModelId",
              Name: "CustomModelId",
              DataType: 'String',
              Example: <RenderMd content={""} />,
              Description: <RenderMd content={"定制模型的ID"} />,
              children: [
              ]
            },
            {
              rowKey: "->Items->ModelReference->FoundationModel",
              Name: "FoundationModel",
              DataType: 'Object',
              Example: <RenderMd content={""} />,
              Description: <RenderMd content={"基础模型"} />,
              children: [
                {
                  rowKey: "->Items->ModelReference->FoundationModel->Name",
                  Name: "Name",
                  DataType: "String",
                  Example: <RenderMd content={""} />,
                  Description: <RenderMd content={"基础模型名称。\n- 请注意模型名称为小写。\n- doubao 1.5 代模型的模型名称格式为 \"doubao-1-5-\\*\\*\"。\n举例： \"Doubao-1.5-pro-32k\" 模型Name字段为 \"doubao-1-5-pro-32k\"。"} />,
                  children: [
                  ]
                },
                {
                  rowKey: "->Items->ModelReference->FoundationModel->ModelVersion",
                  Name: "ModelVersion",
                  DataType: "String",
                  Example: <RenderMd content={""} />,
                  Description: <RenderMd content={"基础模型版本"} />,
                  children: [
                  ]
                },
              ]
            },
          ]
        },
        {
          rowKey: "->Items->Tags",
          Name: "Tags",
          DataType: "Array of Object",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点绑定的标签"} />,
          children: [
            {
              rowKey: "->Items->Tags->Key",
              Name: "Key",
              DataType: 'String',
              Example: <RenderMd content={""} />,
              Description: <RenderMd content={"标签键"} />,
              children: [
              ]
            },
            {
              rowKey: "->Items->Tags->Value",
              Name: "Value",
              DataType: 'String',
              Example: <RenderMd content={""} />,
              Description: <RenderMd content={"标签值"} />,
              children: [
              ]
            },
          ]
        },
        {
          rowKey: "->Items->ProjectName",
          Name: "ProjectName",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"项目名称"} />,
          children: [
          ]
        },
        {
          rowKey: "->Items->Description",
          Name: "Description",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"接入点描述"} />,
          children: [
          ]
        },
    ]
  },
];

return (<Table
  rowKey="rowKey"
  className="openapi-doc-parameter-table"
  columns={columns}
  data={data}
  border={ { cell: true, wrapper: true } }
  scroll={ { x: "auto" } }
  pagination={false}
/>);
```

## 请求示例 
```text
{
  "PageNumber": 1,
  "PageSize": 10,
  "ProjectName": "default",
  "TagFilters": [
    {
      "Key": "SPVdl",
      "Values": [
        "4oQ"
      ]
    }
  ],
  "Filter": {
    "EndpointModelTypes": [
      "rhT"
    ],
    "Statuses": [
      "OM"
    ],
    "ModelVersions": [
      "gQVMJhca1P"
    ],
    "CustomModelIds": [
      "3938w"
    ],
    "FoundationModelName": "vnFbTbR1l",
    "Ids": [
      "592obll5Rho"
    ],
    "Name": "0724147D"
  },
  "SortBy": "4",
  "SortOrder": "lC"
}
```
## 返回示例 
```json
{
  "ResponseMetadata": {
    "RequestId": "20240514213143172211079122D5C1C8",
    "Action": "ListEndpoints",
    "Version": "2024-01-01",
    "Service": "ark",
    "Region": "cn-beijing"
  },
  "Result": {
    "TotalCount": 100,
    "PageNumber": 1,
    "PageSize": 10,
    "Items": [
      {
        "Id": "h3w92m",
        "Name": "TT7LbL8V",
        "Description": "eoxAtz8pb01",
        "ProjectName": "lvaqGj",
        "Tags": [
          {
            "Key": "X5b4S2EiYb",
            "Value": "EJUSY0fl"
          }
        ],
        "ModelReference": {
          "CustomModelId": "V0",
          "FoundationModel": {
            "Name": "i",
            "ModelVersion": "6vXDzwOuB7"
          }
        },
        "EndpointModelType": "gIqecA",
        "ModelUnitId": "K",
        "Status": "mekO1h",
        "UpdateTime": "zmUtyY",
        "CreateTime": "oFBriqbTLll",
        "RateLimit": {
          "Rpm": 91,
          "Tpm": 712
        },
        "StatusReason": "fXFny6N"
      }
    ]
  }
}
```


## 错误码
您可访问[公共错误码](https://www.volcengine.com/docs/82379/1299023)，获取更多错误码信息。



<style>
.volc-md-viewer .arco-table-th {
	min-width: 100px;
}
.volc-md-viewer .openapi-doc-parameter-table-description{
  min-width: 150px;
}
.volc-md-viewer .openapi-doc-errorcode-table-errorcode {
  min-width: 150px;
}
.volc-md-viewer .openapi-doc-errorcode-table-errormessage {
  min-width: 150px;
}
.volc-md-viewer .openapi-doc-errorcode-table-description{
  min-width: 150px;
}
.volc-md-viewer .openapi-doc-parameter-table .arco-table-tr>.arco-table-td:first-child .arco-table-cell {
  display: flex;
}
.volc-md-viewer .openapi-doc-parameter-table .arco-table-tr>.arco-table-td:nth-child(2) .arco-table-cell {
  word-break: normal;
}
</style>
