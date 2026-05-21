创建推理接入点





## 调试
<APILink link="https://api.volcengine.com/api-explorer/?action=CreateEndpoint&groupName=%E7%AE%A1%E7%90%86%E6%8E%A8%E7%90%86%E6%8E%A5%E5%85%A5%E7%82%B9%EF%BC%88Endpoint%EF%BC%89&serviceCode=ark&version=2024-01-01"></APILink>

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
    Example: <RenderMd content={"CreateEndpoint"} />,
    Description: <RenderMd content={"要执行的操作，取值：CreateEndpoint。"} />,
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
    rowKey: '->ServiceInfo',
    Name: 'ServiceInfo',
    DataType: 'Object',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"mlp服务信息，若创建MLP接入点，ServiceInfo的Id和Region必填"} />,
    children: [
        {
          rowKey: '->ServiceInfo->Id',
          Name: 'Id',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"mlp service的唯一Id"} />,
          children: [
          ]
        },
        {
          rowKey: '->ServiceInfo->ModelName',
          Name: 'ModelName',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"mlp的模型名称"} />,
          children: [
          ]
        },
        {
          rowKey: '->ServiceInfo->Region',
          Name: 'Region',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"mlp服务所在地域"} />,
          children: [
          ]
        },
        {
          rowKey: '->ServiceInfo->ServiceName',
          Name: 'ServiceName',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"mlp服务名称"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: '->Domain',
    Name: 'Domain',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"Ark"} />,
    Description: <RenderMd content={"创建接入点的类型。取值： \n- Ark:方舟接入点，\n- Mlp: mlp接入点。为空默认表示方舟接入点"} />,
    children: [
    ]
  },
  {
    rowKey: '->Name',
    Name: 'Name',
    DataType: 'String',
    IsRequired: '是',
    Example: <RenderMd content={"testname"} />,
    Description: <RenderMd content={"接入点名称"} />,
    children: [
    ]
  },
  {
    rowKey: '->Description',
    Name: 'Description',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"TestDescription"} />,
    Description: <RenderMd content={"接入点描述"} />,
    children: [
    ]
  },
  {
    rowKey: '->ModelReference',
    Name: 'ModelReference',
    DataType: 'Object',
    IsRequired: '是',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点接入模型"} />,
    children: [
        {
          rowKey: '->ModelReference->CustomModelId',
          Name: 'CustomModelId',
          DataType: 'String',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"定制模型的ID"} />,
          children: [
          ]
        },
        {
          rowKey: '->ModelReference->FoundationModel',
          Name: 'FoundationModel',
          DataType: 'Object',
          IsRequired: '否',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"基础模型"} />,
          children: [
            {
              rowKey: '->ModelReference->FoundationModel->Name',
              Name: 'Name',
              DataType: 'String',
              IsRequired: '是',
              Example: <RenderMd content={""} />,
              Description: <RenderMd content={"基础模型名称。\n- 请注意模型名称为小写。\n- doubao 1.5 代模型的模型名称格式为 \"doubao-1-5-\\*\\*\"。\n举例： \"Doubao-1.5-pro-32k\" 模型Name字段为 \"doubao-1-5-pro-32k\"。"} />,
              children: [
              ]
            },
            {
              rowKey: '->ModelReference->FoundationModel->ModelVersion',
              Name: 'ModelVersion',
              DataType: 'String',
              IsRequired: '是',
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
    rowKey: '->ModelUnitId',
    Name: 'ModelUnitId',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"模型单元，为空表示后付费；否则预付费"} />,
    children: [
    ]
  },
  {
    rowKey: '->Tags',
    Name: 'Tags',
    DataType: 'Array of Object',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点绑定的标签"} />,
    children: [
        {
          rowKey: '->Tags->Key',
          Name: 'Key',
          DataType: 'String',
          IsRequired: '是',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"标签键"} />,
          children: [
          ]
        },
        {
          rowKey: '->Tags->Value',
          Name: 'Value',
          DataType: 'String',
          IsRequired: '是',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"标签值"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: '->ProjectName',
    Name: 'ProjectName',
    DataType: 'String',
    IsRequired: '否',
    Example: <RenderMd content={"default"} />,
    Description: <RenderMd content={"- 资源所属的项目名称，默认值为default。\n- 若资源不在默认项目中，需填写正确的项目名称，获取项目名称，请查看[文档](https://www.volcengine.com/docs/82379/1359411#%E5%A6%82%E4%BD%95%E8%8E%B7%E5%8F%96%E9%A1%B9%E7%9B%AE%E5%90%8D%E7%A7%B0%EF%BC%88project-name%EF%BC%89%EF%BC%9F)。"} />,
    children: [
    ]
  },
  {
    rowKey: '->DryRun',
    Name: 'DryRun',
    DataType: 'Boolean',
    IsRequired: '否',
    Example: <RenderMd content={"true"} />,
    Description: <RenderMd content={"是否仅对此请求进行预检。取值：\n- true：发送检查请求。\n- false(默认)：发送正常请求"} />,
    children: [
    ]
  },
  {
    rowKey: '->RateLimit',
    Name: 'RateLimit',
    DataType: 'Object',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"接入点限流"} />,
    children: [
        {
          rowKey: '->RateLimit->Tpm',
          Name: 'Tpm',
          DataType: 'Integer',
          IsRequired: '是',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"Tokens Per Minute，每分钟请求 token 数"} />,
          children: [
          ]
        },
        {
          rowKey: '->RateLimit->Rpm',
          Name: 'Rpm',
          DataType: 'Integer',
          IsRequired: '是',
          Example: <RenderMd content={"\\-"} />,
          Description: <RenderMd content={"Requests Per Minute，每分钟请求数"} />,
          children: [
          ]
        },
    ]
  },
  {
    rowKey: '->Moderation',
    Name: 'Moderation',
    DataType: 'Object',
    IsRequired: '否',
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"内容护栏方案"} />,
    children: [
        {
          rowKey: '->Moderation->Strategy',
          Name: 'Strategy',
          DataType: 'String',
          IsRequired: '是',
          Example: <RenderMd content={""} />,
          Description: <RenderMd content={"内容安全护栏方案。取值: \n- Default: 默认方案。更低延迟，广泛覆盖内容安全通用需求\n- Basic：基本方案（公测中）。支持在接口响应中提供命中的风险分类，暂时只包含严重违规和激进行为两类风险。注意：如果是流式接口调用，不建议此方案，会导致吐出的每个分片的长度变长，延时变高"} />,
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
    rowKey: "->Id",
    Name: "Id",
    DataType: "String",
    Example: <RenderMd content={"ep-test-id"} />,
    Description: <RenderMd content={"接入点的ID"} />,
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
{
  "Name": "testname",
  "Description": "TestDescription",
  "ModelReference": {
    "CustomModelId": "SxU71Q1t",
    "FoundationModel": {
      "Name": "yzcHNZMJ736",
      "ModelVersion": "4Rh90omlqN"
    }
  },
  "ModelUnitId": "\\-",
  "Tags": [
    {
      "Key": "B",
      "Value": "3ScqC"
    }
  ],
  "ProjectName": "default",
  "DryRun": true,
  "RateLimit": {
    "Rpm": 651,
    "Tpm": 798
  }
}
```
## 返回示例 
```json
{
  "ResponseMetadata": {
    "RequestId": "20240514212750152186163065FE5A2A",
    "Action": "CreateEndpoint",
    "Version": "2024-01-01",
    "Service": "ark",
    "Region": "cn-beijing"
  },
  "Result": {
    "Id": "ep-test-id"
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
