from django.urls import path
from .api.add_product import AddProduct
from .api.generate_product_id import GetProdID
from .excel.product_bulk_upload import BulkUploadProducts
from .api.get_all_product import ProductPageView
from .api.upload_image import BulkUploadProductImages
from .api.product_image_update import ProductImageDetailAPIView
from .api.product_live_search import ProductLiveSearch
from .api.product_search import ProductSearchView
from .api.product_list import ProductListView
from .api.upload_product_image import UploadProductImage
from .api.import_job_views import (
    BulkUploadV2,
    BulkUploadTemplate,
    ImportJobCommitView,
    ImportJobListView,
    ImportJobDetailView,
)
from .api.product_detail import ProductDetailView, ProductManageView
from .api.related_products import RelatedProductsManageView, RelatedProductsView
from .api.category_list_create import CategoryListCreateView
from .api.category_detail import CategoryDetailView
from .api.category_products import CategoryProductsView
from .api.catalog_import_views import (
    CatalogImportCommitView,
    CatalogImportDetailView,
    CatalogImportImagesView,
    CatalogImportListView,
    CatalogImportMapBrandView,
    CatalogImportRowDetailView,
    CatalogImportRowsView,
)
from .api.photo_inbox_views import (
    PhotoInboxAcceptView,
    PhotoInboxAssignView,
    PhotoInboxBrochureView,
    PhotoInboxDeleteView,
    PhotoInboxIgnoreView,
    PhotoInboxListView,
    PhotoInboxProductSearchView,
    PhotoInboxResuggestView,
    PhotoInboxUnassignView,
    PhotoInboxUploadView,
)

urlpatterns = [
    path('catalog-imports/', CatalogImportListView.as_view(), name="catalog-import-list"),
    path('catalog-imports/<int:pk>/', CatalogImportDetailView.as_view(), name="catalog-import-detail"),
    path('catalog-imports/<int:pk>/rows/', CatalogImportRowsView.as_view(), name="catalog-import-rows"),
    path('catalog-imports/<int:pk>/rows/<int:row_id>/', CatalogImportRowDetailView.as_view(), name="catalog-import-row-detail"),
    path('catalog-imports/<int:pk>/map-brand/', CatalogImportMapBrandView.as_view(), name="catalog-import-map-brand"),
    path('catalog-imports/<int:pk>/commit/', CatalogImportCommitView.as_view(), name="catalog-import-commit"),
    path('catalog-imports/<int:pk>/images/', CatalogImportImagesView.as_view(), name="catalog-import-images"),
    path('photo-inbox/', PhotoInboxListView.as_view(), name="photo-inbox-list"),
    path('photo-inbox/upload/', PhotoInboxUploadView.as_view(), name="photo-inbox-upload"),
    path('photo-inbox/brochures/', PhotoInboxBrochureView.as_view(), name="photo-inbox-brochures"),
    path('photo-inbox/assign/', PhotoInboxAssignView.as_view(), name="photo-inbox-assign"),
    path('photo-inbox/accept/', PhotoInboxAcceptView.as_view(), name="photo-inbox-accept"),
    path('photo-inbox/resuggest/', PhotoInboxResuggestView.as_view(), name="photo-inbox-resuggest"),
    path('photo-inbox/ignore/', PhotoInboxIgnoreView.as_view(), name="photo-inbox-ignore"),
    path('photo-inbox/unassign/', PhotoInboxUnassignView.as_view(), name="photo-inbox-unassign"),
    path('photo-inbox/delete/', PhotoInboxDeleteView.as_view(), name="photo-inbox-delete"),
    path('photo-inbox/products/', PhotoInboxProductSearchView.as_view(), name="photo-inbox-products"),
    path('add/', AddProduct.as_view(), name="add product"),
    path('category/', CategoryListCreateView.as_view(), name="category list create"),
    path('category/<int:category_id>/', CategoryDetailView.as_view(), name="category detail"),
    path('category/<int:category_id>/products/', CategoryProductsView.as_view(), name="category products"),
    path('images/upload/', BulkUploadProductImages.as_view(), name="upload product image"),
    path('get/id', GetProdID.as_view(), name="get product id"),
    path('bulk-upload/', BulkUploadProducts.as_view(), name="bulk-upload"),
    path('bulk-upload/v2/', BulkUploadV2.as_view(), name="bulk-upload-v2"),
    path('bulk-upload/template/', BulkUploadTemplate.as_view(), name="bulk-upload-template"),
    path('import-jobs/', ImportJobListView.as_view(), name="import-job-list"),
    path('import-jobs/<int:pk>/', ImportJobDetailView.as_view(), name="import-job-detail"),
    path('import-jobs/<int:pk>/commit/', ImportJobCommitView.as_view(), name="import-job-commit"),
    path('search/live/', ProductLiveSearch.as_view(), name="product live search"),
    path('search/', ProductSearchView.as_view(), name="productsearch"),
    path("product-images/<int:id>/", ProductImageDetailAPIView.as_view()),
    path(
        '<int:product_id>/related/',
        RelatedProductsView.as_view(),
        name="related-products",
    ),
    path(
        '<int:product_id>/related/manage/',
        RelatedProductsManageView.as_view(),
        name="related-products-manage",
    ),
    path('<int:product_id>/', ProductManageView.as_view(), name="home-page-view"),
    path('<int:product_id>/details/', ProductDetailView.as_view(), name="product-detail"),
    path('', ProductListView.as_view(), name="product list view"),
    path("image/upload/", UploadProductImage.as_view()),
]

