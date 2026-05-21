获取推理接入点





## 调试
<APILink link="https://api.volcengine.com/api-explorer/?action=GetEndpoint&groupName=%E7%AE%A1%E7%90%86%E6%8E%A8%E7%90%86%E6%8E%A5%E5%85%A5%E7%82%B9%EF%BC%88Endpoint%EF%BC%89&serviceCode=ark&version=2024-01-01"></APILink>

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
    Example: <RenderMd content={"GetEndpoint"} />,
    Description: <RenderMd content={"要执行的操作，取值：GetEndpoint。"} />,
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
    rowKey: '->Id',
    Name: 'Id',
    DataType: 'String',
    IsRequired: '是',
    Example: <RenderMd content={"test-ep-id"} />,
    Description: <RenderMd content={"模型接入的ID"} />,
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
    rowKey: "->Moderation",
    Name: "Moderation",
    DataType: "Object",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"内容护栏方案"} />,
    children: [
        {
          rowKey: "->Moderation->Strategy",
          Name: "Strategy",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"内容安全护栏方案。取值: \n- Default: 默认方案。更低延迟，广泛覆盖内容安全通用需求\n- Basic：基本方案（公测中）。支持在接口响应中提供命中的风险分类，暂时只包含严重违规和激进行为两类风险。注意：如果是流式接口调用，不建议此方案，会导致吐出的每个分片的长度变长，延时变高"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: "->CreateTime",
    Name: "CreateTime",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点创建时间，RFC3339格式"} />,
    children: [
    ]
  },
  {
    rowKey: "->Description",
    Name: "Description",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点描述"} />,
    children: [
    ]
  },
  {
    rowKey: "->EndpointModelType",
    Name: "EndpointModelType",
    DataType: "String",
    Example: <RenderMd content={"FoundationModel"} />,
    Description: <RenderMd content={"接入点模型类型。取值: \n- FoundationModel： 基础模型 \n- CustomModel：定制模型"} />,
    children: [
    ]
  },
  {
    rowKey: "->Id",
    Name: "Id",
    DataType: "String",
    Example: <RenderMd content={"ep-***-***"} />,
    Description: <RenderMd content={"推理接入点的ID"} />,
    children: [
    ]
  },
  {
    rowKey: "->ModelReference",
    Name: "ModelReference",
    DataType: "Object",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点接入模型"} />,
    children: [
        {
          rowKey: "->ModelReference->CustomModelId",
          Name: "CustomModelId",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"定制模型的ID"} />,
          children: [
          ]
        },
        {
          rowKey: "->ModelReference->FoundationModel",
          Name: "FoundationModel",
          DataType: "Object",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"基础模型"} />,
          children: [
            {
              rowKey: "->ModelReference->FoundationModel->Name",
              Name: "Name",
              DataType: 'String',
              Example: <RenderMd content={""} />,
              Description: <RenderMd content={"基础模型名称。\n- 请注意模型名称为小写。\n- doubao 1.5 代模型的模型名称格式为 \"doubao-1-5-\\*\\*\"。\n举例： \"Doubao-1.5-pro-32k\" 模型Name字段为 \"doubao-1-5-pro-32k\"。"} />,
              children: [
              ]
            },
            {
              rowKey: "->ModelReference->FoundationModel->ModelVersion",
              Name: "ModelVersion",
              DataType: 'String',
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
    rowKey: "->ModelUnitId",
    Name: "ModelUnitId",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"模型单元"} />,
    children: [
    ]
  },
  {
    rowKey: "->Name",
    Name: "Name",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点名称"} />,
    children: [
    ]
  },
  {
    rowKey: "->ProjectName",
    Name: "ProjectName",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"- 资源所属的项目名称，默认值为default。\n- 若资源不在默认项目中，需填写正确的项目名称，获取项目名称，请查看[文档](https://www.volcengine.com/docs/82379/1359411#%E5%A6%82%E4%BD%95%E8%8E%B7%E5%8F%96%E9%A1%B9%E7%9B%AE%E5%90%8D%E7%A7%B0%EF%BC%88project-name%EF%BC%89%EF%BC%9F)。"} />,
    children: [
    ]
  },
  {
    rowKey: "->RateLimit",
    Name: "RateLimit",
    DataType: "Object",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点限流"} />,
    children: [
        {
          rowKey: "->RateLimit->Tpm",
          Name: "Tpm",
          DataType: "Integer",
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"Tokens Per Minute，每分钟请求 token 数"} />,
          children: [
          ]
        },
        {
          rowKey: "->RateLimit->Rpm",
          Name: "Rpm",
          DataType: "Integer",
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"Requests Per Minute，每分钟请求数"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: "->Status",
    Name: "Status",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点状态"} />,
    children: [
    ]
  },
  {
    rowKey: "->StatusReason",
    Name: "StatusReason",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"状态附加说明信息"} />,
    children: [
    ]
  },
  {
    rowKey: "->SupportScaleTier",
    Name: "SupportScaleTier",
    DataType: "Boolean",
    Example: <RenderMd content={"false"} />,
    Description: <RenderMd content={"是否支持TPM保障包"} />,
    children: [
    ]
  },
  {
    rowKey: "->Tags",
    Name: "Tags",
    DataType: "Array of Object",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点绑定的标签"} />,
    children: [
        {
          rowKey: "->Tags->Key",
          Name: "Key",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"标签键"} />,
          children: [
          ]
        },
        {
          rowKey: "->Tags->Value",
          Name: "Value",
          DataType: "String",
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"标签值"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: "->UpdateTime",
    Name: "UpdateTime",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点更新时间，RFC3339格式"} />,
    children: [
    ]
  },
  {
    rowKey: "->RollingId",
    Name: "RollingId",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点切换的Id\n"} />,
    children: [
    ]
  },
  {
    rowKey: "->ScaleTierId",
    Name: "ScaleTierId",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"如果存在 TPM 保障包，则为 TPM 保障包 ID"} />,
    children: [
    ]
  },
  {
    rowKey: "->BatchOnly",
    Name: "BatchOnly",
    DataType: "Boolean",
    Example: <RenderMd content={"true"} />,
    Description: <RenderMd content={"是否只支持 BatchChat。如果为true，只能访问 Batch 推理接口，否则只能访问在线推理接口。"} />,
    children: [
    ]
  },
  {
    rowKey: "->SupportRolling",
    Name: "SupportRolling",
    DataType: "Boolean",
    Example: <RenderMd content={"false"} />,
    Description: <RenderMd content={"是否支持接入点切换模型版本"} />,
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

## 请求示例 
```text
POST /?Action=GetEndpoint&Version=2024-01-01 HTTP/1.1
Host: open.volcengineapi.com
Content-Type: application/json; charset=UTF-8
X-Date: 20241231T111513Z
X-Content-Sha256: 287e874e******d653b44d21e
Authorization: HMAC-SHA256 Credential=Adfks******wekfwe/20241231/cn-beijing/ark/request, SignedHeaders=host;x-content-sha256;x-date, Signature=47a7d934ff7b37c03938******cd7b8278a40a1057690c401e92246a0e41085f

{
  "Id": "test-ep-id"
}
```
## 返回示例 
```json
{
  "ResponseMetadata": {
    "RequestId": "20241231191522021037040243127434",
    "Action": "GetEndpoint",
    "Version": "2024-01-01",
    "Service": "ark",
    "Region": "cn-beijing"
  },
  "Result": {
    "SupportRolling": false,
    "CreateTime": "ZFC",
    "Description": "4i2e8gPBufo",
    "EndpointModelType": "R3",
    "Id": "n9It",
    "ModelReference": {
      "CustomModelId": "ok",
      "FoundationModel": {
        "Name": "JarKT21",
        "ModelVersion": "EQS"
      }
    },
    "ModelUnitId": "E",
    "Name": "AGEWR",
    "ProjectName": "b0",
    "RateLimit": {
      "Rpm": 118,
      "Tpm": 251
    },
    "Status": "b22",
    "StatusReason": "IQ",
    "SupportScaleTier": false,
    "Tags": [
      {
        "Key": "oT0JUKb9G",
        "Value": "m9PYoDk7"
      }
    ],
    "UpdateTime": "FPPT",
    "RollingId": "gKU9eyRE",
    "ScaleTierId": "kJQWZk2DqL"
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
