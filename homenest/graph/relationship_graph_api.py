"""Admin-only, read-only analytical Graph. No arbitrary queries or imports."""
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Query

from homenest.graph.relationship_graph import GraphUnavailable


def create_relationship_graph_router(current_principal, require_roles):
    router = APIRouter(prefix='/api/v1/admin/graph', tags=['Relationship Graph'])

    @router.get('/snapshot')
    def snapshot(principal=Depends(current_principal),
                 source: Literal['demo','catalog','pipeline'] = 'demo',
                 focus: Annotated[str | None, Query(max_length=80)] = None,
                 hops: Annotated[int, Query(ge=0,le=3)] = 2):
        require_roles(principal, 'Admin')
        from homenest.graph.relationship_graph_service import analysis_snapshot
        try:
            return analysis_snapshot(source=source, focus=focus, hops=hops)
        except GraphUnavailable as error:
            raise HTTPException(503, str(error)) from error
        except LookupError as error:
            raise HTTPException(404, 'Không tìm thấy node trong snapshot Graph mới nhất.') from error
        except ValueError as error:
            raise HTTPException(422, 'Chưa dựng được Graph từ dữ liệu hiện tại; hãy kiểm tra nguồn.') from error
    return router
