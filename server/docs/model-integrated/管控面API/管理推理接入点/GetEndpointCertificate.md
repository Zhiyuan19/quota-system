获取接入点推理应用层加密证书





## 调试
<APILink link="https://api.volcengine.com/api-explorer/?action=GetEndpointCertificate&groupName=%E7%AE%A1%E7%90%86%E6%8E%A8%E7%90%86%E6%8E%A5%E5%85%A5%E7%82%B9%EF%BC%88Endpoint%EF%BC%89&serviceCode=ark&version=2024-01-01"></APILink>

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
    Example: <RenderMd content={"GetEndpointCertificate"} />,
    Description: <RenderMd content={"要执行的操作，取值：GetEndpointCertificate。"} />,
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
    Example: <RenderMd content={"ep-\\*\\*\\*\\*-\\*\\*\\*\\*"} />,
    Description: <RenderMd content={"endpoint ID\n"} />,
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
    rowKey: "->PCAHost",
    Name: "PCAHost",
    DataType: "String",
    Example: <RenderMd content={"Volcano Engine PCA"} />,
    Description: <RenderMd content={"证书方\n"} />,
    children: [
    ]
  },
  {
    rowKey: "->PCAName",
    Name: "PCAName",
    DataType: "String",
    Example: <RenderMd content={"MaaS Crypto SDK Online"} />,
    Description: <RenderMd content={"证书名称"} />,
    children: [
    ]
  },
  {
    rowKey: "->PCAInstanceCertificate",
    Name: "PCAInstanceCertificate",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"PEM 格式的叶子证书"} />,
    children: [
    ]
  },
  {
    rowKey: "->PCASubCACertificate",
    Name: "PCASubCACertificate",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"PEM 格式的中间根证书和根证书"} />,
    children: [
    ]
  },
  {
    rowKey: "->PCARootCACertificate",
    Name: "PCARootCACertificate",
    DataType: "String",
    Example: <RenderMd content={"\\-"} />,
    Description: <RenderMd content={"PEM 格式的根证书"} />,
    children: [
    ]
  },
  {
    rowKey: "->NotAfter",
    Name: "NotAfter",
    DataType: "Long",
    Example: <RenderMd content={"1679673599"} />,
    Description: <RenderMd content={"X509私有证书过期的时间。使用秒级时间戳表示"} />,
    children: [
    ]
  },
  {
    rowKey: "->NotBefore",
    Name: "NotBefore",
    DataType: "Long",
    Example: <RenderMd content={"1678794684"} />,
    Description: <RenderMd content={"X509私有证书开始生效的时间。使用秒级时间戳表示"} />,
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
POST /?Action=GetEndpointCertificate&Version=2024-01-01 HTTP/1.1
Host: ark.cn-beijing.volcengineapi.com
Content-Type: application/json; charset=UTF-8
X-Date: 20240925T074408Z
X-Content-Sha256: 287e874e******d653b44d21e
Authorization: HMAC-SHA256 Credential=Adfks******wekfwe/20240925/cn-beijing/ark/request, SignedHeaders=host;x-content-sha256;x-date, Signature=47a7d934ff7b37c03938******cd7b8278a40a1057690c401e92246a0e41085f

{
  "Id": "ep-20240522022935-4pwju"
}
```
## 返回示例 
```json
{
  "ResponseMetadata": {
    "RequestId": "2024092515442219622214919971137B",
    "Action": "GetEndpointCertificate",
    "Version": "2024-01-01",
    "Service": "ark",
    "Region": "cn-beijing"
  },
  "Result": {
    "PCAHost": "Volcano Engine PCA",
    "PCAName": "MaaS Crypto SDK Online",
    "PCAInstanceCertificate": "-----BEGIN CERTIFICATE-----\nMIICxjC-----END CERTIFICATE-----\n",
    "PCASubCACertificate": "-----BEGIN CERTIFICATE-----\nMIIDCDCCAq-----END CERTIFICATE-----\n",
    "PCARootCACertificate": "-----BEGIN CERTIFICATE-----\nMIIDCzCCArCgA-----END CERTIFICATE-----\n",
    "NotAfter": 1679673599,
    "NotBefore": 1678794684
  }
}
```


## 错误码
下表为您列举了该接口与业务逻辑相关的错误码。公共错误码请参见[公共错误码](https://www.volcengine.com/docs/82379/1299023)文档。
```mixin-react
const columns = [
  {
    title: '状态码',
    dataIndex: 'HttpCode',
    width: '12%',
    className: 'openapi-doc-errorcode-table-httpcode'
  },
  {
    title: '错误码',
    dataIndex: 'ErrorCode',
    width: '22%',
    className: 'openapi-doc-errorcode-table-errorcode'
  },
  {
    title: '错误信息',
    dataIndex: 'ErrorMessage',
    width: '33%',
    className: 'openapi-doc-errorcode-table-errormessage'
  },
  {
    title: '说明',
    dataIndex: 'Description',
    width: '33%',
    className: 'openapi-doc-errorcode-table-description'
  },
];

const data = [
  {
    HttpCode: 404,
    ErrorCode: 'NotFound.{{Parameter}}',
    ErrorMessage: <RenderMd content={"The specified {{ResourceType}} {{ResourceContent}} is not found."} />,
    Description: <RenderMd content={"指定资源找不到。请确认参数后重试。"} />,
  },
  {
    HttpCode: 500,
    ErrorCode: 'InternalError',
    ErrorMessage: <RenderMd content={"The request has failed due to an unknown error."} />,
    Description: <RenderMd content={"未知错误，请稍后重试。如果多次尝试仍失败，请提交工单。"} />,
  },
];

return (<Table
  columns={columns}
  data={data}
  border={ { cell: true, wrapper: true } }
  scroll={ { x: "auto" } }
  pagination={false}
/>);
```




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
