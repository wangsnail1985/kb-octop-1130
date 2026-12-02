import { useEffect, useState } from "react";
import { Button, Card, Form, Input, Select, Typography, message } from "antd";
import { LogIn } from "lucide-react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { authApi, type DevLoginBody } from "../../api/modules/auth";
import { setAuthToken } from "../../api/request";

/**
 * Login page. OIDC mode: the button redirects to the external user system.
 * Dev mode (no external system configured): a contract-shaped claims form
 * so the role matrix can be exercised end-to-end.
 */
export default function LoginPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [loading, setLoading] = useState(false);
  const [oidcBusy, setOidcBusy] = useState(false);
  const [oidcMode, setOidcMode] = useState(false);
  const [form] = Form.useForm<DevLoginBody>();

  // 外部 OIDC 已配置时展示外部登录按钮;否则用契约式开发登录。
  useEffect(() => {
    authApi
      .mode()
      .then(({ oidc }) => setOidcMode(oidc))
      .catch(() => setOidcMode(false));
  }, []);

  useEffect(() => {
    const token = params.get("token");
    if (token) {
      setAuthToken(token);
      // Full reload so the app shell re-bootstraps the session identity.
      void authApi
        .exchangeToken(token)
        .then(() => window.location.replace("/knowledge-bases"))
        .catch(() => window.location.replace("/login"));
    }
  }, [params, navigate]);

  const devLogin = async (values: DevLoginBody) => {
    setLoading(true);
    try {
      const payload: DevLoginBody = { ...values };
      const raw = values.departments as unknown;
      if (typeof raw === "string") {
        const text = (raw as string).trim();
        payload.departments = text ? JSON.parse(text) : [];
      } else if (Array.isArray(raw)) {
        payload.departments = raw;
      } else {
        payload.departments = [];
      }
      const { token } = await authApi.devLogin(payload);
      setAuthToken(token);
      // Full reload so the app shell re-bootstraps the session identity.
      window.location.replace("/knowledge-bases");
    } catch (error) {
      message.error((error as Error).message || "登录失败");
    } finally {
      setLoading(false);
    }
  };

  const oidcLogin = async () => {
    setOidcBusy(true);
    try {
      const { url } = await authApi.loginUrl();
      window.location.href = url;
    } catch (error) {
      message.error((error as Error).message || "外部登录不可用");
      setOidcBusy(false);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 24,
      }}
    >
      <Card style={{ width: 420 }}>
        <Typography.Title level={3} style={{ marginTop: 0 }}>
          知识库服务
        </Typography.Title>
        <Typography.Paragraph type="secondary">
          登录以使用学校 / 部门知识库与检索。
        </Typography.Paragraph>
        {oidcMode ? (
          <Button type="primary" icon={<LogIn size={15} />} loading={oidcBusy} onClick={oidcLogin} block>
            使用外部账号登录
          </Button>
        ) : (
          <Form<DevLoginBody>
            form={form}
            layout="vertical"
            onFinish={devLogin}
            initialValues={{
              sub: "",
              name: "",
              role: "school_admin",
              school_id: "school_demo",
              school_name: "演示学校",
            }}
          >
            <Form.Item name="sub" label="用户 ID(sub)" rules={[{ required: true }]}>
              <Input placeholder="u_1001" />
            </Form.Item>
            <Form.Item name="name" label="姓名">
              <Input placeholder="张三" />
            </Form.Item>
            <Form.Item name="role" label="角色" rules={[{ required: true }]}>
              <Select
                options={[
                  { value: "system_admin", label: "系统管理员" },
                  { value: "school_admin", label: "学校管理员" },
                  { value: "dept_admin", label: "部门管理员" },
                  { value: "dept_user", label: "部门用户" },
                ]}
                onChange={(role) => {
                  // 仅当部门字段为空时填演示值;用户先填的内容不被覆盖。
                  if (
                    (role === "dept_admin" || role === "dept_user") &&
                    !String(form.getFieldValue("departments") || "").trim()
                  ) {
                    form.setFieldValue(
                      "departments",
                      '[{"dept_id":"d_demo","name":"演示部门","school_id":"school_demo","school_name":"演示学校"}]' as unknown as DevLoginBody["departments"],
                    );
                  }
                }}
              />
            </Form.Item>
            <Form.Item name="school_id" label="学校 ID">
              <Input placeholder="school_demo" />
            </Form.Item>
            <Form.Item name="school_name" label="学校名称">
              <Input placeholder="演示学校" />
            </Form.Item>
            <Form.Item
              name="departments"
              label="部门(JSON 数组)"
              tooltip='例如 [{"dept_id":"d_demo","name":"演示部门","school_id":"school_demo","school_name":"演示学校"}]'
            >
              <Input placeholder="留空表示无部门归属" />
            </Form.Item>
            <Button type="primary" htmlType="submit" icon={<LogIn size={15} />} loading={loading} block>
              登录
            </Button>
          </Form>
        )}
      </Card>
    </div>
  );
}
