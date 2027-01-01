# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from transbridge.paratranz.paratranz_client import ParatranzClient


class ParatranzMailsAPI(ParatranzClient):
    _private_responses = True

    def list_mails(self, page: int = 1, page_size: int = 50, *, cancellation=None):
        """获取私信列表（分页）"""
        return self._request("GET", "/mails", params={"page": page, "pageSize": page_size}, cancellation=cancellation)

    def send_mail(self, to: int, content: str):
        """
        发送私信

        Args:
            to: 接收者用户 ID
            content: 私信内容（支持 Markdown）
        """
        return self._request(
            "POST",
            "/mails",
            json={"to": to, "content": content},
            sensitive_values=(content,),
            expected_statuses=(200, 201, 204),
        )

    def get_conversation(self, user_id: int, *, before: int | None = None, limit: int | None = None, cancellation=None):
        """
        获取与某用户的私信。默认近 50 条，最多 100 条。before 查询 ID 更小的记录。

        Returns:
            Mail 数组，每项含 id, createdAt, from, to, content, html, status（0=未读, 1=已读）
        """
        return self._request(
            "GET",
            f"/mails/conversations/{user_id}",
            params={"before": before, "limit": limit},
            cancellation=cancellation,
        )
